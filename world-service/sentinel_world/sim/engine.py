"""World simulation engine (M2): deterministic, seeded tick loop.

Tick order (PLAN section 4, world-service part):
 1. Advance environment: wind, weather, storms, seismic field, hidden worm process.
 2. Emit sensor telemetry (noise, spoofs, storm burial).
 3. Every 4 ticks: build features, run the risk model, storm nowcast, water forecast.
 4. Sensor consistency, evidence and trust; quarantine and release.
 5. Planners on their triggers: rescue, thumpers, harvest assignment and routing, water LP.
 6. Move entities; resolve worm and storm effects, extraction, deliveries, tanks.
 7. KPIs and snapshot.
Transactions, fraud and the ledger are the integrity service's.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from ..config import Params, load_params_for_preset, load_preset
from ..ml.features import StaticLayers, build_features
from ..ml.risk_model import RiskModel
from ..ml.storm import StormNowcaster
from ..ml.water_model import WaterModel, water_features
from ..planning.astar import astar
from ..planning.costs import CostField, blended_risk
from ..planning.harvest import HarvestInputs, HarvestParams, plan_harvest, plan_nearest
from ..planning.pareto import ParetoPoint, mark_dominated
from ..planning.rescue import Alert, dispatch
from ..planning.thumper import RouteExposure, place_thumpers
from ..planning.water_lp import plan_water
from ..rng import Streams
from ..trust.sensor_check import SensorChecker, sensor_evidence
from ..trust.sensor_heal import IDW, Kriging, recommend_sites
from ..trust.trust import TrustStore
from ..world.entities import World, build_world
from ..world.environment import Environment
from ..world.hidden_process import HiddenWormProcess, ThumperState
from .events import FOREIGN_EVENTS, WORLD_EVENTS, fill_defaults, richest_field, schedule_for_seed, sensor_nearest
from .policies import Policy, make_policy
from .tape import b64_grid


@lru_cache(maxsize=1)
def _risk_model() -> RiskModel:
    return RiskModel.load()


@lru_cache(maxsize=1)
def _water_model() -> WaterModel:
    return WaterModel.load()


def reload_models() -> None:
    _risk_model.cache_clear()
    _water_model.cache_clear()


# ------------------------------------------------------------------ entity state
@dataclass
class Harvester:
    idx: int
    id: str
    name: str
    pos: np.ndarray
    status: str = "ok"               # ok, lost
    task: str = "idle"               # idle, to_field, extracting, to_refinery, to_depot, airlift
    route: list = field(default_factory=list)
    ridx: int = 0
    field_i: int | None = None
    dest: int | None = None          # refinery index
    depot: int | None = None
    cargo: float = 0.0
    fuel: float = 100.0
    extract_left: int = 0
    rescuer: int | None = None
    rolled: set = field(default_factory=set)
    planned_cost: float = 0.0
    replanned_at: int = -1
    field_ticks: int = 0
    lost_tick: int | None = None
    lost_cause: str | None = None
    stranded_until: int | None = None
    resume: tuple | None = None

    @property
    def cell(self) -> tuple[int, int]:
        return int(round(self.pos[0])), int(round(self.pos[1]))

    def remaining_route(self) -> list:
        return self.route[self.ridx:]


@dataclass
class Carrier:
    idx: int
    id: str
    name: str
    pos: np.ndarray
    task: str = "idle"               # idle, to_source, to_outpost
    route: list = field(default_factory=list)
    ridx: int = 0
    source: int | None = None
    outpost: int | None = None
    plan_kl: float = 0.0
    load_kl: float = 0.0
    eta_tick: int = 0


@dataclass
class Rescuer:
    idx: int
    id: str
    name: str
    pos: np.ndarray
    home: np.ndarray
    task: str = "idle"               # idle, to_harvester, airlift, returning
    target: int | None = None
    drop: np.ndarray | None = None


@dataclass
class Outpost:
    idx: int
    id: str
    name: str
    cell: tuple[int, int]
    pop: int
    cap_l: float
    level_l: float
    windtrap_l: float                # mean supply per tick
    windtrap_ratio: float
    demand_ema: float = 0.0
    supply_ema: float = 0.0
    fc: tuple[float, float, float] = (0.0, 0.0, 0.0)
    shortage_flag: bool = False


@dataclass
class Source:
    idx: int
    id: str
    name: str
    kind: str                        # depot, vendor
    cell: tuple[int, int]
    stock_kl: float
    trust: float = 0.9


class Engine:
    def __init__(self, seed: int, policy: str | Policy = "sentinel_full", *, preset: str = "arrakis",
                 params: Params | None = None, scenario: list[dict] | str | None = "auto", ticks: int | None = None,
                 overrides: dict | None = None, compute_pareto: bool = True, risk_model: RiskModel | None = None,
                 water_model: WaterModel | None = None, record_internals: bool = False):
        self.preset = load_preset(preset)
        p = load_params_for_preset(self.preset, params)
        self.policy = make_policy(policy) if isinstance(policy, str) else policy
        ov = dict(self.policy.overrides)
        ov.update(overrides or {})
        if ov:
            p = p.with_overrides(ov)
        self.p = p
        self.seed = int(seed)
        self.n = p.grid.size
        self.ticks_total = int(ticks or p.grid.run_ticks)
        self.tick = 0
        self.speed = 1
        self.compute_pareto = compute_pareto
        self.record_internals = record_internals
        self.rs = Streams(self.seed)
        self.world: World = build_world(self.seed, p)
        t = self.world.terrain
        self.env = Environment(p, self.n, self.rs["environment"])
        self.hidden = HiddenWormProcess(p, t, self.rs["worm"])
        self.risk_model = risk_model or _risk_model()
        self.water_model = water_model or _water_model()
        self.static = StaticLayers(t.dune, t.rock_dist_km, t.spice, t.elevation, t.slope)
        self.nowcast = StormNowcaster(self.n)
        self.M = p.profit.machine_loads * p.harvest.cargo_t * p.profit.spice_price
        fitted = self.risk_model.meta.get("gamma_fitted")
        self.gamma = float(fitted) if (p.profit.gamma_source == "fitted" and fitted) else float(p.profit.gamma)
        self.beta_live = p.cost.beta
        self.profit_weight_live = self.preset.objective.profit_weight
        self._build_entities()
        self._build_sensors()
        # scenario
        if scenario == "auto":
            self.schedule = schedule_for_seed(self.seed, self.ticks_total, self.world, p)
        elif scenario is None:
            self.schedule = []
        else:
            self.schedule = sorted([dict(e) for e in scenario], key=lambda e: (e["tick"], e["type"]))
        self._sched_i = 0
        # dynamic state
        self.S = np.zeros((self.n, self.n))
        self.S_plan = np.zeros((self.n, self.n))
        self.p_map = np.zeros((self.n, self.n))
        self.R = np.zeros((self.n, self.n))
        self.R_hi = np.zeros((self.n, self.n))
        self.R_blend = np.zeros((self.n, self.n))
        self.seis_hist: deque = deque(maxlen=5)
        self.last_event_tick = np.full((self.n, self.n), -10_000, dtype=np.int64)
        self.discs: list[dict] = []                   # active danger discs
        self.events_now: list[tuple[int, int]] = []
        self.worm_log: list[tuple[int, int, int]] = []
        self.hotspots: list[dict] = []
        self.alerts: deque = deque(maxlen=24)
        self._alert_id = 0
        self.active_events: list[dict] = []
        self.event_log: list[dict] = []
        self._ev_id = 0
        self.spoofs: dict[int, tuple[int, float]] = {}
        self.diversions: dict[int, tuple[int, float]] = {}
        self.supply_cuts: dict[int, int] = {}
        self.surge_hint: tuple[float, float] | None = None
        self.thumpers: list[dict] = []
        self._thumper_id = 0
        self.rescue_assign: list[dict] = []
        self.rescue_unsaved: list[dict] = []
        self.pareto: list[dict] = []
        self.imputed: list[tuple[int, int]] = []
        self.sensor_sites: list[dict] = []
        self.counterparty_trust: dict[str, float] = {}
        self.harvest_dirty = True
        self.water_dirty = True
        self._cf_h: CostField | None = None
        self._cf_c: CostField | None = None
        self._cf_static = CostField.build(t.elevation, None, None, p.cost.kappa_s, 0.0, 0.0)
        self.kpi = {"spice_delivered_t": 0.0, "harvesters_lost": 0, "lost_worm": 0, "lost_storm": 0,
                    "water_shortage_hours": 0.0, "harvesters_saved": 0, "thumpers_deployed": 0,
                    "spoofs_caught": 0, "replans_risk": 0, "worm_events": 0, "strandings": 0}
        self.money = {"revenue": 0.0, "fuel": 0.0, "replacement": 0.0, "thumpers": 0.0,
                      "shortage_penalty": 0.0, "water_purchase": 0.0, "rescue": 0.0}
        self.crew_litres = 0.0
        self.internals: list[dict] = []
        self._leg2: dict[int, list] = {}
        self._rescue_zone: dict[int, tuple[int, int]] = {}
        self.hidden.reloc_rng = self.rs["thumper_reloc"]
        self.sensor_flag_ticks: dict[int, int] = {}
        self.spoof_catches: list[dict] = []
        self._spoof_caught: dict[int, bool] = {}
        # warm start: one forecast so tick 0 has a map
        self._observe()
        if self.policy.forecasts or self.policy.shadow_forecast:
            self._forecast()

    # ================================================================== setup
    def _build_entities(self) -> None:
        p, w = self.p, self.world
        g = self.rs["roster_dyn"]
        self.harvesters = [Harvester(i, s.id, s.name, np.array(s.cell, dtype=float), fuel=p.harvest.fuel_capacity)
                           for i, s in enumerate(w.harvesters)]
        self.carriers = [Carrier(i, s.id, s.name, np.array(s.cell, dtype=float)) for i, s in enumerate(w.carriers)]
        self.rescuers = [Rescuer(i, s.id, s.name, np.array(s.cell, dtype=float), np.array(s.cell, dtype=float))
                         for i, s in enumerate(w.rescuers)]
        wp = p.water
        self.outposts = []
        for i, s in enumerate(w.by_kind("outpost")):
            pop = s.attrs["pop"]
            mean_d = pop * wp.litres_per_person_day / p.grid.ticks_per_day
            cap = mean_d * p.grid.ticks_per_day * wp.tank_days
            ratio = float(g.uniform(*wp.windtrap_ratio))
            lvl = float(g.uniform(*wp.initial_level)) * cap
            self.outposts.append(Outpost(i, s.id, s.name, s.cell, pop, cap, lvl, ratio * mean_d, ratio,
                                         demand_ema=mean_d, supply_ema=ratio * mean_d))
        self.sources = []
        for s in w.by_kind("depot"):
            self.sources.append(Source(len(self.sources), s.id, s.name, "depot", s.cell, float(g.uniform(*wp.depot_stock_kl))))
        for s in w.by_kind("vendor"):
            self.sources.append(Source(len(self.sources), s.id, s.name, "vendor", s.cell, float(wp.vendor_stock_kl)))
        self.refineries = w.by_kind("refinery")
        self.depots = w.by_kind("depot")
        self.fields_stock = w.terrain.field_stock.copy()
        self.fields_spice = np.array([w.terrain.spice[y, x] for x, y in w.terrain.fields])

    def _build_sensors(self) -> None:
        p = self.p
        self.sensor_cells = np.array([s.cell for s in self.world.sensors], dtype=float)
        m = len(self.sensor_cells)
        tp = p.trust
        self.sensor_trust = TrustStore([s.id for s in self.world.sensors], tp.t0, tp.eta_up, tp.eta_down,
                                       tp.quarantine_below, tp.release_above, frozen=not self.policy.screening)
        sp = p.sensors
        self.checker = SensorChecker(self.sensor_cells, sp.noise_sigma, sp.neighbours, sp.spoof_z, sp.spoof_ticks,
                                     sp.jump_sigma, sp.high_side_discount)
        # per-sensor residual scale from independent draws of the natural field
        from scipy import ndimage

        g = self.rs["sensor_calib"]
        sig = p.environment.seismic_corr_cells / 2.0
        xs, ys = self.sensor_cells[:, 0].astype(int), self.sensor_cells[:, 1].astype(int)
        samples = []
        for _ in range(40):
            f = ndimage.gaussian_filter(g.standard_normal((self.n, self.n)), sig, mode="wrap") * self.env._nat_scale
            samples.append(f[ys, xs])
        self.checker.calibrate(np.array(samples))
        self.idw = IDW(self.sensor_cells, self.n)
        self.kriging = Kriging(self.sensor_cells, self.n, p.environment.seismic_corr_cells / 2.0, sp.noise_sigma)
        self.readings = np.zeros(m)
        self.consistency = np.ones(m)
        self.sensor_z = np.zeros(m)
        self.sensor_flag = np.zeros(m, dtype=bool)
        self.offline_until = np.full(m, -1, dtype=int)
        self.last_good = np.zeros(m)
        self.last_good_tick = np.full(m, -1, dtype=int)
        self.held = np.zeros(m, dtype=bool)
        self._good_buf: deque = deque()

    # ================================================================== helpers
    def _alert(self, severity: str, text: str, entity_id: str | None = None) -> None:
        self._alert_id += 1
        self.alerts.append({"id": f"W{self._alert_id}", "severity": severity, "text": text,
                            "entity_id": entity_id, "tick": self.tick})

    def _cell_name(self, x: float, y: float) -> str:
        return f"{chr(ord('A') + int(x) // 8)}{int(y) // 8 + 1}"

    def ref_trust(self, i: int) -> float:
        return float(self.counterparty_trust.get(self.refineries[i].id, self.p.trust.t0))

    def ref_eligible(self, i: int) -> bool:
        if not self.policy.use_trust:
            return True
        return self.ref_trust(i) >= self.p.trust.quarantine_below

    def sensor_weights(self) -> np.ndarray:
        online = self.offline_until < self.tick
        if self.policy.use_trust:
            w = self.sensor_trust.weight(self.p.trust.sensor_full_weight, self.p.trust.sensor_zero_weight)
            w = w * ~self.checker.latched           # a flagged sensor is excluded at once
        else:
            w = np.ones(len(self.sensor_cells))
        return w * online

    def harvester_amps(self) -> tuple[np.ndarray, np.ndarray]:
        e = self.p.environment
        pos, amp = [], []
        for h in self.harvesters:
            if h.status != "ok" or h.task == "airlift":
                continue
            pos.append(h.pos)
            amp.append(e.bump_extracting if h.task == "extracting" else (e.bump_moving if h.task != "idle" else 0.0))
        return (np.array(pos) if pos else np.zeros((0, 2))), np.array(amp)

    # ================================================================== tick
    def step(self) -> dict:
        p = self.p
        self.tick += 1
        self._apply_schedule()
        # 1. environment
        env = self.env
        env.advance_wind()
        env.update_weather(self.tick)
        env.advance_storms()
        env.advance_seismic()
        hp, ha = self.harvester_amps()
        env.advance_traffic(hp)
        self.S = env.storm_field()
        self.bump_field = env.harvester_bump_field(hp, ha)
        self.seis_total = env.natural + env.anomaly_field() + self.bump_field
        thumps = [ThumperState(tuple(t["cell"]), t["ticks_left"]) for t in self.thumpers]
        self.events_now = self.hidden.step(self.tick, self.seis_total, env.traffic, thumps)
        for x, y in self.events_now:
            self.discs.append({"cell": (x, y), "ticks": p.worm.disc_ticks, "id": len(self.worm_log)})
            self.worm_log.append((self.tick, x, y))
            env.add_aftershock(x, y)
            r = p.worm.recent_radius
            y0, y1, x0, x1 = max(0, y - r), min(self.n, y + r + 1), max(0, x - r), min(self.n, x + r + 1)
            yy, xx = np.mgrid[y0:y1, x0:x1]
            m = (xx - x) ** 2 + (yy - y) ** 2 <= r * r
            self.last_event_tick[y0:y1, x0:x1][m] = self.tick
        self.kpi["worm_events"] += len(self.events_now)
        # 2. sensors
        self._observe()
        # 3. forecasts
        if self.tick % p.model.forecast_every == 0 and (self.policy.forecasts or self.policy.shadow_forecast):
            self._forecast()
        # 4. sensor screening and trust
        self._screen_sensors()
        # 5. planners
        self._plan()
        # 6. move and resolve
        self._move_and_resolve()
        self._update_water()
        self._decay_timers()
        if self.record_internals:
            self.internals.append({"tick": self.tick, "net": self._net_now.copy()})
        return self.snapshot()

    def run(self, ticks: int | None = None, keep_frames: bool = True) -> list[dict]:
        frames = []
        for _ in range(ticks or self.ticks_total):
            fr = self.step()
            if keep_frames:
                frames.append(fr)
        return frames

    # ================================================================== schedule and injects
    def _apply_schedule(self) -> None:
        while self._sched_i < len(self.schedule) and self.schedule[self._sched_i]["tick"] <= self.tick:
            ev = self.schedule[self._sched_i]
            self._sched_i += 1
            self.inject(ev["type"], ev.get("params"), scripted=True)

    def inject(self, ev_type: str, params: dict | None = None, scripted: bool = False) -> dict:
        if ev_type in FOREIGN_EVENTS:
            return {"status": "not_owned", "detail": f"{ev_type} is handled by the integrity service"}
        if ev_type not in WORLD_EVENTS:
            raise ValueError(f"unknown event type {ev_type}")
        pr = fill_defaults(ev_type, params)
        g = self.rs["inject"]
        w = self.world
        end = self.tick
        target = None
        if ev_type == "storm_front":
            s = self.env.spawn_storm(edge=pr["edge"], radius=float(pr["radius"]), peak=float(pr["peak"]),
                                     life=int(pr["life"]), speed=float(pr["speed"]), injected=True)
            end = self.tick + s.life
            self._alert("warn", f"Storm front entering from the {pr['edge'].upper()}, radius {pr['radius']:.0f} km")
        elif ev_type == "worm_surge":
            if "cell" not in pr:
                f = richest_field(w)
                fx, fy = w.terrain.fields[f]
                pr["cell"] = [float(fx + g.uniform(-1.5, 1.5)), float(fy + g.uniform(-1.5, 1.5))]
            cx, cy = pr["cell"]
            self.env.add_surge(float(cx), float(cy), float(pr["amp"]), float(pr["sigma"]), int(pr["ticks"]), int(pr.get("ramp", 6)))
            self.surge_hint = (float(cx), float(cy))
            end = self.tick + int(pr["ticks"])
            target = self._cell_name(cx, cy)
        elif ev_type == "sensor_spoof":
            sid = pr.get("sensor_id")
            if sid is None:
                ref = self.surge_hint or tuple(w.terrain.fields[richest_field(w)])
                sid = sensor_nearest(w, ref)
                pr["sensor_id"] = sid
            i = [s.id for s in w.sensors].index(sid)
            self.spoofs[i] = (self.tick + int(pr["ticks"]), float(pr["value"]))
            end = self.tick + int(pr["ticks"])
            target = sid
        elif ev_type == "water_diversion":
            oid = pr.get("outpost_id") or self.outposts[int(g.integers(0, len(self.outposts)))].id
            pr["outpost_id"] = oid
            i = [o.id for o in self.outposts].index(oid)
            self.diversions[i] = (self.tick + int(pr["ticks"]), float(pr["factor"]))
            end = self.tick + int(pr["ticks"])
            target = oid
        elif ev_type == "supply_cut":
            sid = pr.get("source_id") or self.sources[int(g.integers(0, len(self.sources)))].id
            pr["source_id"] = sid
            i = [s.id for s in self.sources].index(sid)
            self.supply_cuts[i] = self.tick + int(pr["ticks"])
            end = self.tick + int(pr["ticks"])
            target = sid
            self.water_dirty = True
            self._alert("warn", f"Supply cut at {self.sources[i].name} for {int(pr['ticks']) // 4} h", sid)
        self._ev_id += 1
        rec = {"id": f"E{self._ev_id}", "type": ev_type, "params": pr, "start": self.tick, "end": end,
               "target": target, "scripted": scripted}
        self.active_events.append(rec)
        self.event_log.append(rec)
        return {"status": "ok", "event": rec}

    def _decay_timers(self) -> None:
        self.active_events = [e for e in self.active_events if e["end"] > self.tick]
        self.spoofs = {i: v for i, v in self.spoofs.items() if v[0] > self.tick}
        self.diversions = {i: v for i, v in self.diversions.items() if v[0] > self.tick}
        self.supply_cuts = {i: v for i, v in self.supply_cuts.items() if v > self.tick}
        self.discs = [dict(d, ticks=d["ticks"] - 1) for d in self.discs if d["ticks"] > 1]
        for t in self.thumpers:
            t["ticks_left"] -= 1
        self.thumpers = [t for t in self.thumpers if t["ticks_left"] > 0]

    # ================================================================== sensing
    def _observe(self) -> None:
        p = self.p
        m = len(self.sensor_cells)
        g = self.rs["sensors"]
        noise = g.standard_normal(m) * p.sensors.noise_sigma
        bury = g.random(m)
        xs, ys = self.sensor_cells[:, 0].astype(int), self.sensor_cells[:, 1].astype(int)
        if not hasattr(self, "seis_total"):
            self.seis_total = self.env.natural.copy()
            self.bump_field = np.zeros((self.n, self.n))
        r = self.seis_total[ys, xs] + noise
        for i, (_until, val) in self.spoofs.items():
            r[i] = val + noise[i] * 0.5
        # storm burial (sensor self-healing, N12)
        if self.preset.modules.sensor_healing:
            Sl = self.S[ys, xs]
            newly = (Sl > p.sensors.storm_bury_intensity) & (bury < p.sensors.storm_bury_prob) & (self.offline_until < self.tick)
            for i in np.where(newly)[0]:
                self.offline_until[i] = self.tick + p.sensors.offline_ticks
                self._alert("info", f"{self.world.sensors[i].name} buried by sand, readings imputed for 6 h", self.world.sensors[i].id)
        self.readings = r
        w = self.sensor_weights()
        # seismic estimate: interpolate the natural component (reading minus the vibration predicted
        # from known harvester positions), then add the predicted vibration back at every cell
        natural = r - self.bump_field[ys, xs]
        w = np.maximum(w, 0.0)
        # hold-last-good: an excluded sensor (quarantined, flagged or buried) is replaced by its last
        # trusted natural reading, fading toward the neighbours' estimate with a 24-tick time constant
        # commit a reading as "last good" only 3 ticks later, if the sensor is still in good standing
        # (a spoof is usually flagged within 3 ticks, so its first readings never become the reference)
        good_now = (w >= 0.999) & (self.sensor_trust.T >= self.p.trust.release_above)
        self._good_buf.append((self.tick, natural.copy(), good_now))
        if len(self._good_buf) > 3:
            t_old, nat_old, g_old = self._good_buf.popleft()
            commit = g_old & good_now
            self.last_good[commit] = nat_old[commit]
            self.last_good_tick[commit] = t_old
        held = (w <= 1e-6) & (self.last_good_tick >= 0)
        if held.any() and (w > 0).any():
            others = self.kriging.field(natural, w)[ys, xs]
            decay = np.exp(-(self.tick - self.last_good_tick) / 24.0)
            natural = np.where(held, decay * self.last_good + (1 - decay) * others, natural)
            w = np.where(held, 0.5 * decay, w)
        self.held = held
        seis = self.kriging.field(natural, w) + self.bump_field
        self.seis_hist.append(seis)
        bad = (self.offline_until >= self.tick) | (self.sensor_trust.quarantined if self.policy.use_trust else np.zeros(m, bool))
        self.imputed = self.idw.imputed_cells(bad, self.p.sensors.coverage_radius)

    def _screen_sensors(self) -> None:
        if not self.policy.screening:
            return
        xs, ys = self.sensor_cells[:, 0].astype(int), self.sensor_cells[:, 1].astype(int)
        bump_pred = self.bump_field[ys, xs]
        online = self.offline_until < self.tick
        w = self.sensor_weights() if self.policy.use_trust else online.astype(float)
        cons, z, flag = self.checker.check(self.readings, bump_pred, w, online)
        self.consistency, self.sensor_z, self.sensor_flag = cons, z, flag
        for i in np.where(flag)[0]:
            if i not in self.sensor_flag_ticks:
                self.sensor_flag_ticks[int(i)] = self.tick
            if i in self.spoofs and i not in self._spoof_caught:
                start = next((e["start"] for e in reversed(self.event_log)
                              if e["type"] == "sensor_spoof" and e["params"].get("sensor_id") == self.world.sensors[i].id), self.tick)
                self._spoof_caught[int(i)] = True
                self.spoof_catches.append({"sensor_id": self.world.sensors[i].id, "spoof_start": start,
                                           "caught_tick": self.tick, "latency_ticks": self.tick - start})
                self.kpi["spoofs_caught"] += 1
        for i in list(self._spoof_caught):
            if i not in self.spoofs:
                del self._spoof_caught[i]
        for i in list(self.sensor_flag_ticks):
            if self.sensor_trust.T[i] > self.p.trust.release_above and not flag[i] and self.tick - self.sensor_flag_ticks[i] > 24:
                del self.sensor_flag_ticks[i]
        ev = sensor_evidence(cons, flag)
        newly_q, newly_r = self.sensor_trust.update(ev)
        for i in newly_q:
            s = self.world.sensors[i]
            if self.policy.use_trust:
                self._alert("critical", f"{s.name} reading disagrees with neighbours (z {z[i]:.1f}), quarantined; risk map rebuilt", s.id)
                self.harvest_dirty = True
            else:
                self._alert("warn", f"{s.name} flagged inconsistent (z {z[i]:.1f}); no action under this policy", s.id)
        for i in newly_r:
            s = self.world.sensors[i]
            self._alert("info", f"{s.name} consistent again, released from quarantine", s.id)

    # ================================================================== forecasting
    def features_now(self) -> np.ndarray:
        """The 14 Threat Oracle features for every cell at this tick (observable data only)."""
        p = self.p
        env = self.env
        hour = (self.tick % p.grid.ticks_per_day) / p.grid.ticks_per_day * 24.0
        tse = (self.tick - self.last_event_tick).astype(float)
        return build_features(self.seis_hist[-1], self.seis_hist[0], env.traffic, env.wind_speed(), self.S, tse,
                              hour, env.temp_c, self.static)

    def water_features_now(self, fc: dict) -> np.ndarray:
        p = self.p
        hour = (self.tick % p.grid.ticks_per_day) / p.grid.ticks_per_day * 24.0
        cells = np.array([o.cell for o in self.outposts])
        smax = np.maximum.reduce([fc[4], fc[8], fc[12]])[cells[:, 1], cells[:, 0]]
        return water_features(np.array([o.level_l / o.cap_l for o in self.outposts]),
                              np.array([o.demand_ema for o in self.outposts]),
                              np.array([o.supply_ema for o in self.outposts]), smax, hour,
                              np.array([o.pop for o in self.outposts], dtype=float),
                              np.array([o.windtrap_ratio for o in self.outposts]),
                              np.array([o.cap_l for o in self.outposts]))

    def _forecast(self) -> None:
        p = self.p
        self.nowcast.observe(self.S, self.tick)
        X = self.features_now()
        self._X = X
        self.p_map, self.R, self.R_hi = self.risk_model.predict_risk(X, self.n)
        self.R_blend = blended_risk(self.R, self.R_hi, p.cost.rho)
        fc = self.nowcast.forecast(self.S, [4, 8, 12])
        self.S_fc = fc
        self.S_plan = np.maximum.reduce([self.S, fc[4], fc[8]])
        self._hotspots()
        if self.policy.forecasts:
            self._water_forecast(fc)
            self._cf_h = CostField.build(self.world.terrain.elevation, self.S_plan, self.R_blend,
                                         p.cost.kappa_s, p.cost.kappa_w, self.beta_live)
            self._cf_c = CostField.build(self.world.terrain.elevation, self.S_plan, None, p.cost.kappa_s, p.cost.kappa_w, 0.0)
            self._check_routes()
            if self.tick % 24 == 0 or not self.sensor_sites:
                self._recommend_sensor_sites()

    def _hotspots(self) -> None:
        p = self.p
        pm = self.p_map.copy()
        pm[self.world.terrain.rock] = 0
        flat = np.argsort(-pm.ravel())
        chosen: list[tuple[int, int]] = []
        for idx in flat:
            y, x = divmod(int(idx), self.n)
            if all(abs(x - a) > 2 or abs(y - b) > 2 for a, b in chosen):
                chosen.append((x, y))
            if len(chosen) == p.model.hotspots:
                break
        rows = np.array([self._X[y * self.n + x] for x, y in chosen]) if chosen else np.zeros((0, 14))
        drivers = self.risk_model.drivers(rows) if len(rows) else []
        out = []
        H = p.model.label_horizon
        for (x, y), dr in zip(chosen, drivers):
            pv = float(self.p_map[y, x])
            out.append({"cell": [x, y], "p": pv, "r": float(self.R[y, x]), "eta_ticks": self._eta(pv, H),
                        "drivers": dr, "label": self._cell_name(x, y)})
        self.hotspots = out

    @staticmethod
    def _eta(pv: float, H: int) -> int:
        """Ticks until a worm event at 25% cumulative probability, from the H-tick probability."""
        if pv <= 0:
            return H
        hz = 1.0 - (1.0 - min(pv, 0.999)) ** (1.0 / H)
        t25 = math.log(0.75) / math.log(1.0 - hz)
        return int(max(1, min(H, math.floor(t25))))

    def _water_forecast(self, fc: dict) -> None:
        p = self.p
        X = self.water_features_now(fc)
        lo, mid, hi = self.water_model.predict(X, p.water.forecast_horizon)
        transit = np.zeros(len(self.outposts))
        for c in self.carriers:
            if c.outpost is not None and c.task in ("to_source", "to_outpost") and c.eta_tick <= self.tick + p.water.forecast_horizon:
                transit[c.outpost] += (c.load_kl if c.task == "to_outpost" else c.plan_kl) * 1000.0
        for i, o in enumerate(self.outposts):
            add = transit[i] / o.cap_l
            o.fc = (float(min(1, lo[i] + add)), float(min(1, mid[i] + add)), float(min(1, hi[i] + add)))
            flag = o.fc[0] < p.water.shortage_fraction
            if flag and not o.shortage_flag:
                self.water_dirty = True
                self._alert("warn", f"{o.name}: p10 water at +6 h is {o.fc[0] * 100:.0f}% (below {p.water.shortage_fraction * 100:.0f}%)", o.id)
            o.shortage_flag = flag

    def _recommend_sensor_sites(self) -> None:
        p = self.p
        online = self.offline_until < self.tick
        trusted = online & (~self.sensor_trust.quarantined if self.policy.use_trust else True)
        value = 0.05 + self.R * (0.2 + self.world.terrain.spice)
        sites = recommend_sites(self.sensor_cells[trusted].astype(int), value, self.world.terrain.rock,
                                p.sensors.coverage_radius, p.sensors.max_new_sites)
        self.sensor_sites = [{"cell": list(c), "gain": float(g)} for c, g in sites]

    # ================================================================== planning
    def _check_routes(self) -> None:
        """Sentinel replan triggers: route risk above threshold, or cost up by more than 10%."""
        p = self.p
        thr = p.harvest.replan_route_risk
        for h in self.harvesters:
            if h.status != "ok" or h.task in ("idle", "airlift"):
                continue
            rem = h.remaining_route()
            if h.task == "extracting":
                # leave early when one more tick costs more in expected loss than it earns
                x, y = h.cell
                r = float(self.R_blend[y, x])
                earn = p.profit.spice_price * p.harvest.yield_t_per_tick * float(self.fields_spice[h.field_i]) * self.profit_weight_live
                if self.M * self.gamma * r > earn:
                    self._abort_extraction(h, f"risk {r:.2f} at field outweighs yield")
                continue
            if not rem:
                continue
            xs = np.array([c[0] for c in rem])
            ys = np.array([c[1] for c in rem])
            mx = float(self.R_blend[ys, xs].max())
            cost_now = self._cf_h.path_cost([h.cell] + rem) if len(rem) else 0.0
            if mx > thr or (h.planned_cost > 0 and cost_now > h.planned_cost * (1 + p.harvest.replan_cost_change)):
                if h.task == "to_field":
                    # first try a new route to the same field; give the field up only if it is now too risky
                    fx, fy = (int(v) for v in self.world.terrain.fields[h.field_i])
                    path, cost = self._route(self._cf_h, h.cell, (fx, fy))
                    field_r = float(self.R_blend[max(0, fy - 1):fy + 2, max(0, fx - 1):fx + 2].mean())
                    path_r = max((float(self.R_blend[y, x]) for x, y in path), default=0.0)
                    if path and path_r <= thr and field_r <= thr:
                        h.route, h.ridx, h.planned_cost = path, 0, cost
                    else:
                        h.task = "idle"
                        h.route, h.ridx = [], 0
                        self.harvest_dirty = True
                else:
                    self._reroute(h)
                self.kpi["replans_risk"] += 1
                h.replanned_at = self.tick

    def _abort_extraction(self, h: Harvester, why: str) -> None:
        h.extract_left = 0
        self.kpi["replans_risk"] += 1
        h.replanned_at = self.tick
        self._alert("warn", f"{h.name} leaving field early: {why}", h.id)
        if h.cargo > 0.05:
            self._send_to_refinery(h)
        else:
            h.task = "idle"
            h.route, h.ridx = [], 0
            self.harvest_dirty = True

    def _cf_for_harvest(self) -> CostField:
        if self.policy.forecasts and self._cf_h is not None:
            return self._cf_h
        return self._cf_static

    def _route(self, cf: CostField, a: tuple[int, int], b: tuple[int, int]) -> tuple[list, float]:
        path, cost = astar(cf, a, b)
        return (path[1:] if path else []), cost

    def _best_refinery(self, cell: tuple[int, int]) -> int:
        self._cf_for_harvest()
        best, bi = np.inf, 0
        for i, r in enumerate(self.refineries):
            if not self.ref_eligible(i):
                continue
            d = math.hypot(r.cell[0] - cell[0], r.cell[1] - cell[1])
            if self.policy.use_trust:
                d += self.p.cost.delta * (1 - self.ref_trust(i)) / 2.0
            if d < best:
                best, bi = d, i
        return bi

    def _send_to_refinery(self, h: Harvester) -> None:
        d = self._best_refinery(h.cell)
        h.dest = d
        h.task = "to_refinery"
        h.route, cost = self._route(self._cf_for_harvest(), h.cell, self.refineries[d].cell)
        h.ridx = 0
        h.planned_cost = cost

    def _reroute(self, h: Harvester) -> None:
        if h.task == "to_refinery":
            self._send_to_refinery(h)
        elif h.task == "to_depot" and h.depot is not None:
            h.route, h.planned_cost = self._route(self._cf_for_harvest(), h.cell, self.depots[h.depot].cell)
            h.ridx = 0

    def _plan(self) -> None:
        p = self.p
        pol = self.policy
        # refuel / deliver for idle harvesters first
        for h in self.harvesters:
            if h.status != "ok" or h.task != "idle":
                continue
            if h.cargo > 0.05:
                self._send_to_refinery(h)
            elif h.fuel < p.harvest.refuel_below * p.harvest.fuel_capacity:
                dists = [math.hypot(d.cell[0] - h.pos[0], d.cell[1] - h.pos[1]) for d in self.depots]
                h.depot = int(np.argmin(dists))
                h.task = "to_depot"
                h.route, h.planned_cost = self._route(self._cf_for_harvest(), h.cell, self.depots[h.depot].cell)
                h.ridx = 0
        if pol.rescue and pol.forecasts and self.preset.modules.rescue_dispatch:
            self._rescue()
        if pol.thumpers and pol.forecasts and self.preset.modules.thumpers and self.tick % p.model.forecast_every == 0:
            self._thumpers()
        idle = [h for h in self.harvesters if h.status == "ok" and h.task == "idle"]
        if pol.optimisers:
            due = self.tick % p.harvest.replan_every == 0 or self.harvest_dirty
            if due:
                # only idle harvesters are (re)assigned; crawlers en route keep their sortie unless a
                # risk trigger in _check_routes releases them
                self._assign(idle)
                if self.compute_pareto and self.preset.modules.pareto and (self.tick % p.pareto.every == 0 or not self.pareto):
                    self._pareto()
                self.harvest_dirty = False
        elif idle:
            self._assign(idle)
        if pol.forecasts:
            if self.tick % p.water.replan_every == 0 or self.water_dirty:
                self._plan_water_lp()
                self.water_dirty = False
        else:
            self._plan_water_baseline()

    def _harvest_inputs(self, hs: list[Harvester], occupied: set[int]) -> tuple[HarvestInputs, list[int]]:
        t = self.world.terrain
        fidx = [i for i in range(len(t.fields)) if i not in occupied and self.fields_stock[i] > 1.0]
        R = self.R_blend if self.policy.forecasts else np.zeros((self.n, self.n))
        frisk = np.array([float(R[max(0, y - 1):y + 2, max(0, x - 1):x + 2].mean()) for x, y in t.fields[fidx]]) if fidx else np.zeros(0)
        inp = HarvestInputs(
            harvester_cells=[h.cell for h in hs],
            field_cells=[tuple(int(v) for v in t.fields[i]) for i in fidx],
            field_spice=self.fields_spice[fidx],
            field_stock=self.fields_stock[fidx],
            field_risk=frisk,
            dest_cells=[r.cell for r in self.refineries],
            dest_trust=np.array([self.ref_trust(i) if self.policy.use_trust else 1.0 for i in range(len(self.refineries))]),
            dest_eligible=np.array([self.ref_eligible(i) for i in range(len(self.refineries))]),
            risk=R,
            cargo_space=np.array([self.p.harvest.cargo_t - h.cargo for h in hs]),
            fuel_frac=np.array([h.fuel / self.p.harvest.fuel_capacity for h in hs]),
        )
        return inp, fidx

    def _harvest_params(self, beta_scale_profit: float | None = None) -> HarvestParams:
        p = self.p
        return HarvestParams(P=p.profit.spice_price, Y=p.harvest.yield_t_per_tick, W=p.harvest.work_window,
                             c_fuel=p.profit.c_fuel, M=self.M, gamma=self.gamma,
                             delta=p.cost.delta if self.policy.use_trust else 0.0,
                             profit_weight=beta_scale_profit if beta_scale_profit is not None else self.profit_weight_live,
                             speed=p.harvest.speed_cells, beta=self.beta_live if self.policy.forecasts else 0.0,
                             c_time=p.profit.c_time, fuel_per_cell=p.harvest.fuel_per_km * p.grid.cell_km,
                             fuel_capacity=p.harvest.fuel_capacity)

    def _occupied_fields(self, exclude: list[Harvester]) -> set[int]:
        """Fields being worked or already targeted by another harvester (one harvester per field)."""
        ex = {h.idx for h in exclude}
        return {h.field_i for h in self.harvesters
                if h.status == "ok" and h.idx not in ex and h.field_i is not None
                and h.task in ("extracting", "to_field")}

    def _assign(self, hs: list[Harvester]) -> None:
        if not hs:
            return
        occupied = self._occupied_fields(hs)
        if self.policy.collect:
            g = self.rs["collect"]
            t = self.world.terrain
            for h in hs:
                choices = [i for i in range(len(t.fields)) if i not in occupied and self.fields_stock[i] > 1.0]
                if not choices:
                    continue
                f = int(choices[int(g.integers(0, len(choices)))])
                occupied.add(f)
                self._start_sortie(h, f, self._best_refinery(tuple(t.fields[f])), None, 0.0)
            return
        inp, fidx = self._harvest_inputs(hs, occupied)
        cf = self._cf_for_harvest()
        if self.policy.optimisers:
            sorties = plan_harvest(cf, inp, self._harvest_params())
        else:
            sorties = plan_nearest(cf, inp)
        chosen = {s.h for s in sorties}
        if self.policy.optimisers:
            # an idle harvester that got no sortie refuels now unless its tank is nearly full
            # (the planner rules out sorties the remaining fuel cannot cover)
            for i, h in enumerate(hs):
                if i not in chosen and h.task == "idle" and h.fuel < 0.9 * self.p.harvest.fuel_capacity:
                    dists = [math.hypot(d.cell[0] - h.pos[0], d.cell[1] - h.pos[1]) for d in self.depots]
                    h.depot = int(np.argmin(dists))
                    h.task = "to_depot"
                    h.route, h.planned_cost = self._route(self._cf_for_harvest(), h.cell, self.depots[h.depot].cell)
                    h.ridx = 0
        for s in sorties:
            h = hs[s.h]
            f = fidx[s.f]
            if h.task == "to_field" and h.field_i == f:
                continue
            self._start_sortie(h, f, s.d, s.path_hf[1:] if s.path_hf else None, cf.path_cost(s.path_hf) if s.path_hf else 0.0)
        for i, h in enumerate(hs):
            if i not in chosen and h.task == "to_field":
                h.task = "idle"
                h.route, h.ridx = [], 0

    def _start_sortie(self, h: Harvester, f: int, d: int, path: list | None, cost: float) -> None:
        fc = tuple(int(v) for v in self.world.terrain.fields[f])
        if path is None:
            path, cost = self._route(self._cf_for_harvest(), h.cell, fc)
        h.field_i, h.dest, h.task = f, d, "to_field"
        h.route, h.ridx, h.planned_cost = path, 0, cost
        h.replanned_at = self.tick
        if not path:
            h.task = "extracting" if h.cell == fc else "idle"
            h.extract_left = self.p.harvest.work_window

    def _pareto(self) -> None:
        p = self.p
        hs = [h for h in self.harvesters if h.status == "ok" and h.task in ("idle", "to_field", "to_depot")]
        if not hs:
            hs = [h for h in self.harvesters if h.status == "ok" and h.task != "airlift"]
        if not hs:
            self.pareto = []
            return
        occupied = self._occupied_fields(hs)
        inp, _ = self._harvest_inputs(hs, occupied)
        crew_lpt = p.harvest.crew_size * p.water.litres_per_person_day * 6.0 / p.grid.ticks_per_day * (1 - p.water.recycling_index)
        pts: list[ParetoPoint] = []
        for b in p.pareto.beta_grid:
            cf = CostField.build(self.world.terrain.elevation, self.S_plan, self.R_blend, p.cost.kappa_s, p.cost.kappa_w, float(b))
            for wgt in p.pareto.profit_grid:
                hp_ = self._harvest_params(float(wgt))
                hp_.beta = float(b)
                ss = plan_harvest(cf, inp, hp_)
                pts.append(ParetoPoint(float(b), float(wgt), sum(s.exp_tonnes for s in ss), sum(s.p_loss for s in ss),
                                       sum(s.crew_ticks for s in ss) * crew_lpt))
        mark_dominated(pts)
        out, seen = [], set()
        for pt in pts:
            key = (round(pt.exp_tonnes, 2), round(pt.exp_loss, 3))
            if pt.dominated or key in seen:
                continue
            seen.add(key)
            out.append({"weights": {"beta": pt.beta, "profit": pt.profit_weight}, "exp_tonnes": pt.exp_tonnes,
                        "exp_loss": pt.exp_loss, "water_use": pt.water_use,
                        "selected": abs(pt.beta - self.beta_live) < 1e-9 and abs(pt.profit_weight - self.profit_weight_live) < 1e-9})
        self.pareto = out

    def select_pareto(self, beta: float, profit: float) -> None:
        self.beta_live = float(beta)
        self.profit_weight_live = float(profit)
        for pt in self.pareto:
            pt["selected"] = abs(pt["weights"]["beta"] - beta) < 1e-9 and abs(pt["weights"]["profit"] - profit) < 1e-9
        if self.policy.forecasts:
            p = self.p
            self._cf_h = CostField.build(self.world.terrain.elevation, self.S_plan, self.R_blend, p.cost.kappa_s, p.cost.kappa_w, self.beta_live)
        self.harvest_dirty = True

    # ---------------------------------------------------------------- rescue
    def _rescue(self) -> None:
        p = self.p
        rp = p.rescue
        busy = {a["harvester_id"] for a in self.rescue_assign}
        hot = [hs for hs in self.hotspots if hs["r"] >= rp.alert_r]
        alerts: list[Alert] = []
        for h in self.harvesters:
            # extracting crawlers are left to the expected-value exit rule; idle ones sit on rock
            if h.status != "ok" or h.task in ("airlift", "idle", "extracting") or h.id in busy:
                continue
            if self.world.terrain.rock[h.cell[1], h.cell[0]]:
                continue
            best, best_cell = None, None
            for hs in hot:
                hx, hy = hs["cell"]
                d = math.hypot(h.pos[0] - hx, h.pos[1] - hy)
                eta_h = 0
                if d > rp.alert_radius:
                    rem = h.remaining_route()
                    hit = [k for k, c in enumerate(rem) if abs(c[0] - hx) <= 1 and abs(c[1] - hy) <= 1]
                    if not hit:
                        continue
                    eta_h = int(math.ceil(hit[0] / p.harvest.speed_cells))
                dl = hs["eta_ticks"] + eta_h - 1
                own = self._ticks_in_zone(h, hx, hy, rp.alert_radius)
                if own <= dl:
                    continue                      # it will be out of the zone in time without help
                # worth a flight only if the exposure it avoids is worth more than the flight
                if self.M * self.gamma * hs["r"] * min(own, 24) < rp.flight_cost:
                    continue
                if best is None or dl < best:
                    best, best_cell = dl, (hx, hy)
            if best is not None:
                alerts.append(Alert(h.idx, (float(h.pos[0]), float(h.pos[1])), int(max(0, best))))
                self._rescue_zone[h.idx] = best_cell
        free = [r for r in self.rescuers if r.task == "idle"]
        res = dispatch([(float(r.pos[0]), float(r.pos[1])) for r in free], alerts, rp.speed_cells, rp.big_cost)
        for ri, hi, eta in res.assignments:
            r = free[ri]
            h = self.harvesters[hi]
            r.task, r.target = "to_harvester", hi
            h.rescuer = r.idx
            self.money["rescue"] += rp.flight_cost
            self.rescue_assign.append({"rescuer_id": r.id, "harvester_id": h.id, "eta": eta, "tick": self.tick})
            self._alert("critical", f"{r.name} dispatched to {h.name}, arrival in {eta} ticks", h.id)
        self.rescue_unsaved = [{"harvester_id": self.harvesters[hi].id, "shortfall_ticks": sf} for hi, sf in res.unsaved]

    def _ticks_in_zone(self, h: Harvester, hx: int, hy: int, radius: float) -> int:
        """Ticks until the harvester's own plan takes it out of the zone around (hx, hy)."""
        sp = self.p.harvest.speed_cells
        if h.task == "extracting":
            return h.extract_left + int(math.ceil(radius / sp))
        t, inside_seen = 0.0, False
        for c in [h.cell] + h.remaining_route():
            inside = math.hypot(c[0] - hx, c[1] - hy) <= radius
            inside_seen |= inside
            if inside_seen and not inside:
                return int(math.ceil(t))
            t += 1.0 / sp
        return int(math.ceil(t)) + 99          # route ends inside the zone

    # ---------------------------------------------------------------- thumpers
    def _thumpers(self) -> None:
        p = self.p
        th = p.thumper
        slots = th.max_active - len(self.thumpers)
        if slots <= 0:
            return
        life = th.life_ticks
        steps = int(math.ceil(p.harvest.speed_cells * life))
        ex: list[RouteExposure] = []
        for h in self.harvesters:
            if h.status != "ok" or h.task in ("idle", "airlift"):
                continue
            if h.task == "extracting":
                ex.append(RouteExposure(np.array([h.cell]), float(min(h.extract_left, life)) - 1.0))
            else:
                cells = ([h.cell] + h.remaining_route())[:steps]
                ex.append(RouteExposure(np.array(cells), 0.0, 1.0 / p.harvest.speed_cells))
        choices = place_thumpers(self.R_blend, self.world.terrain.rock, ex, slots, th.radius, th.relocation_prob,
                                 th.decoy_radius, th.cost, self.M, self.gamma)
        for c in choices:
            self.deploy_thumper(c.cell, saving=c.saving)

    def deploy_thumper(self, cell: tuple[int, int], saving: float | None = None) -> dict:
        th = self.p.thumper
        if len(self.thumpers) >= th.max_active:
            return {"status": "rejected", "detail": "maximum active thumpers reached"}
        x, y = int(cell[0]), int(cell[1])
        if self.world.terrain.rock[y, x]:
            return {"status": "rejected", "detail": "thumpers must be placed on sand"}
        self._thumper_id += 1
        t = {"id": f"THP-{self._thumper_id:02d}", "cell": [x, y], "ticks_left": th.life_ticks,
             "saving": float(saving) if saving is not None else None}
        self.thumpers.append(t)
        self.money["thumpers"] += th.cost
        self.kpi["thumpers_deployed"] += 1
        self._alert("info", f"Thumper deployed at {self._cell_name(x, y)} for {th.life_ticks // 4} h"
                    + (f", expected saving {saving:,.0f} solari" if saving else ""), t["id"])
        return {"status": "ok", "thumper": t}

    def recommend_thumpers(self) -> list[dict]:
        if not self.policy.forecasts:
            return []
        saved = list(self.thumpers)
        self.thumpers = []
        try:
            p = self.p
            th = p.thumper
            ex = []
            steps = int(math.ceil(p.harvest.speed_cells * th.life_ticks))
            for h in self.harvesters:
                if h.status != "ok" or h.task in ("idle", "airlift"):
                    continue
                if h.task == "extracting":
                    ex.append(RouteExposure(np.array([h.cell]), float(min(h.extract_left, th.life_ticks)) - 1.0))
                else:
                    ex.append(RouteExposure(np.array(([h.cell] + h.remaining_route())[:steps]), 0.0, 1.0 / p.harvest.speed_cells))
            ch = place_thumpers(self.R_blend, self.world.terrain.rock, ex, th.max_active - len(saved), th.radius,
                                th.relocation_prob, th.decoy_radius, th.cost, self.M, self.gamma)
        finally:
            self.thumpers = saved
        return [{"cell": list(c.cell), "saving": c.saving} for c in ch]

    # ---------------------------------------------------------------- water
    def _source_available(self, s: Source) -> bool:
        return s.idx not in self.supply_cuts and s.stock_kl > 0.5

    def _plan_water_lp(self) -> None:
        p = self.p
        idle = [c for c in self.carriers if c.task == "idle"]
        if not idle:
            return
        target = p.water.target_fraction
        need = np.array([max(0.0, target - o.fc[0]) * o.cap_l / 1000.0 for o in self.outposts])
        # do not double-ship: subtract water already planned for each outpost
        for c in self.carriers:
            if c.outpost is not None and c.task != "idle":
                need[c.outpost] = max(0.0, need[c.outpost] - c.plan_kl)
        if need.sum() < 0.5:
            return
        cf = self._cf_c or self._cf_static
        dist, _ = cf.from_sources([s.cell for s in self.sources])
        onodes = [cf.node(o.cell) for o in self.outposts]
        pc = dist[:, onodes]
        pops = np.array([o.pop for o in self.outposts], dtype=float)
        w = p.water.unmet_weight * np.sqrt(pops / pops.mean())
        trust = np.array([s.trust if self.policy.use_trust else 1.0 for s in self.sources])
        quar = np.array([(not self._source_available(s)) or (self.policy.use_trust and s.trust < p.trust.quarantine_below)
                         for s in self.sources])
        stock = np.array([s.stock_kl for s in self.sources])
        plan = plan_water(pc, stock, need, w, trust, quar, len(idle) * p.water.carrier_kl,
                          p.cost.lambda_T if self.policy.use_trust else 0.0)
        flows = [(plan.flows[s, o], s, o) for s in range(len(self.sources)) for o in range(len(self.outposts)) if plan.flows[s, o] > 0.5]
        flows.sort(key=lambda t: (-t[0], t[1], t[2]))
        for kl, s, o in flows:
            while kl > 0.5 and idle:
                src = self.sources[s]
                ci = int(np.argmin([math.hypot(c.pos[0] - src.cell[0], c.pos[1] - src.cell[1]) for c in idle]))
                c = idle.pop(ci)
                self._dispatch_carrier(c, s, o, min(p.water.carrier_kl, kl), cf)
                kl -= p.water.carrier_kl

    def _plan_water_baseline(self) -> None:
        p = self.p
        idle = [c for c in self.carriers if c.task == "idle"]
        if not idle:
            return
        served = {c.outpost for c in self.carriers if c.task != "idle"}
        low = [o for o in self.outposts if o.level_l / o.cap_l < p.water.baseline_trigger and o.idx not in served]
        low.sort(key=lambda o: (-o.pop, o.idx))
        for o in low:
            if not idle:
                break
            srcs = [s for s in self.sources if self._source_available(s)]
            if not srcs:
                break
            s = min(srcs, key=lambda s: (math.hypot(s.cell[0] - o.cell[0], s.cell[1] - o.cell[1]), s.idx))
            ci = int(np.argmin([math.hypot(c.pos[0] - s.cell[0], c.pos[1] - s.cell[1]) for c in idle]))
            c = idle.pop(ci)
            self._dispatch_carrier(c, s.idx, o.idx, p.water.carrier_kl, self._cf_static)

    def _dispatch_carrier(self, c: Carrier, s: int, o: int, kl: float, cf: CostField) -> None:
        src = self.sources[s]
        c.route, _ = self._route(cf, (int(round(c.pos[0])), int(round(c.pos[1]))), src.cell)
        leg2 = astar(cf, src.cell, self.outposts[o].cell)[0]
        c.ridx = 0
        c.task, c.source, c.outpost, c.plan_kl, c.load_kl = "to_source", s, o, float(kl), 0.0
        c.eta_tick = self.tick + int(math.ceil((len(c.route) + len(leg2)) / self.p.water.carrier_speed_cells))
        self._leg2[c.idx] = leg2[1:] if leg2 else []

    # ================================================================== movement and resolution
    def _advance(self, pos: np.ndarray, route: list, ridx: int, budget: float) -> tuple[np.ndarray, int, float]:
        moved = 0.0
        while budget > 1e-9 and ridx < len(route):
            tx, ty = route[ridx]
            dx, dy = tx - pos[0], ty - pos[1]
            d = math.hypot(dx, dy)
            if d <= budget:
                pos = np.array([float(tx), float(ty)])
                ridx += 1
                budget -= d
                moved += d
            else:
                pos = pos + np.array([dx, dy]) / d * budget
                moved += budget
                budget = 0.0
        return pos, ridx, moved

    def _move_and_resolve(self) -> None:
        p = self.p
        hp_ = p.harvest
        # harvesters
        for h in self.harvesters:
            if self.policy.collect and h.status == "lost" and self.tick - (h.lost_tick or 0) >= 24:
                # data collection only: a replacement crawler leaves the nearest depot
                d = min(self.depots, key=lambda d: (math.hypot(d.cell[0] - h.pos[0], d.cell[1] - h.pos[1]), d.id))
                h.status, h.task, h.pos, h.route, h.ridx = "ok", "idle", np.array(d.cell, dtype=float), [], 0
                h.fuel, h.cargo, h.field_i, h.lost_cause = self.p.harvest.fuel_capacity, 0.0, None, None
            if h.status != "ok" or h.task == "airlift":
                continue
            x, y = h.cell
            if h.task == "extracting":
                h.field_ticks += 1
                f = h.field_i
                amt = min(hp_.yield_t_per_tick * float(self.fields_spice[f]), hp_.cargo_t - h.cargo, self.fields_stock[f])
                amt = max(0.0, amt)
                h.cargo += amt
                self.fields_stock[f] -= amt
                h.extract_left -= 1
                h.fuel -= 0.15
                self.money["fuel"] += 0.15 / hp_.fuel_per_km * p.profit.c_fuel
                self.crew_litres += self._crew_lpt()
                full = h.cargo >= hp_.cargo_t - 1e-6 or self.fields_stock[f] <= 1e-6
                if h.extract_left <= 0 and not full and self.policy.optimisers and self.policy.forecasts:
                    # adaptive dwell: keep extracting while one more tick earns more than its expected loss
                    r = float(self.R_blend[y, x])
                    earn = p.profit.spice_price * hp_.yield_t_per_tick * float(self.fields_spice[f]) * self.profit_weight_live
                    if self.M * self.gamma * r < earn and h.fuel > 0.3 * hp_.fuel_capacity:
                        h.extract_left = 1
                if h.extract_left <= 0 or full:
                    self._send_to_refinery(h)
                continue
            if h.task == "idle":
                continue
            if h.stranded_until is not None:
                if self.tick < h.stranded_until:
                    continue                      # waiting for the fuel run
                h.stranded_until = None
                h.fuel = 0.3 * hp_.fuel_capacity
                self.money["fuel"] += p.profit.fuel_run_cost
            if h.fuel <= 0.0:
                d = min(self.depots, key=lambda d: (math.hypot(d.cell[0] - h.pos[0], d.cell[1] - h.pos[1]), d.id))
                wait = int(math.ceil(math.hypot(d.cell[0] - h.pos[0], d.cell[1] - h.pos[1]) / p.water.carrier_speed_cells)) + 2
                h.stranded_until = self.tick + wait
                self.kpi["strandings"] += 1
                self._alert("warn", f"{h.name} out of fuel at {self._cell_name(x, y)}; fuel run arriving in {wait} ticks", h.id)
                continue
            S_local = float(self.S[y, x])
            budget = hp_.speed_cells / (1.0 + S_local)
            h.pos, h.ridx, moved = self._advance(h.pos, h.route, h.ridx, budget)
            burn = moved * hp_.fuel_per_km
            h.fuel = max(0.0, h.fuel - burn)
            self.money["fuel"] += moved * p.profit.c_fuel
            self.crew_litres += self._crew_lpt()
            if h.ridx >= len(h.route):
                self._arrive(h)
        # rescuers
        for r in self.rescuers:
            if r.task == "idle":
                continue
            if r.task == "to_harvester":
                h = self.harvesters[r.target]
                if h.status != "ok":
                    r.task, r.target = "returning", None
                    self.rescue_assign = [a for a in self.rescue_assign if a["harvester_id"] != h.id]
                    continue
                r.pos, arrived = self._fly(r.pos, h.pos, p.rescue.speed_cells)
                if arrived:
                    # lift the crawler just past the danger zone along its own route, so it can carry on;
                    # if the route ends inside the zone, take it to the nearest refinery instead
                    hx, hy = self._rescue_zone.get(h.idx, h.cell)
                    rem = h.remaining_route()
                    k = next((i for i, c in enumerate(rem)
                              if math.hypot(c[0] - hx, c[1] - hy) > p.rescue.alert_radius + 1.5), None)
                    if k is not None and h.task in ("to_field", "to_refinery", "to_depot"):
                        h.resume = (h.task, rem[k + 1:])
                        r.drop = np.array(rem[k], dtype=float)
                    else:
                        ref = min(range(len(self.refineries)), key=lambda i: (math.hypot(self.refineries[i].cell[0] - h.pos[0], self.refineries[i].cell[1] - h.pos[1]), i))
                        h.resume, h.dest = None, ref
                        r.drop = np.array(self.refineries[ref].cell, dtype=float)
                    h.task, h.route, h.ridx = "airlift", [], 0
                    r.task = "airlift"
            elif r.task == "airlift":
                h = self.harvesters[r.target]
                r.pos, arrived = self._fly(r.pos, r.drop, p.rescue.speed_cells)
                h.pos = r.pos.copy()
                if arrived:
                    if h.resume is not None:
                        h.task, h.route = h.resume
                        h.ridx, h.resume, h.rescuer = 0, None, None
                        if not h.route:            # dropped at its destination
                            self._arrive(h)
                    else:
                        self._deliver(h)
                        h.task, h.rescuer = "idle", None
                    self.kpi["harvesters_saved"] += 1
                    self._alert("info", f"{h.name} airlifted to safety by {r.name}", h.id)
                    self.rescue_assign = [a for a in self.rescue_assign if a["harvester_id"] != h.id]
                    r.task, r.target = "returning", None
                    self.harvest_dirty = True
            elif r.task == "returning":
                r.pos, arrived = self._fly(r.pos, r.home, p.rescue.speed_cells)
                if arrived:
                    r.task = "idle"
        # carriers
        for c in self.carriers:
            if c.task == "idle":
                continue
            x, y = int(round(c.pos[0])), int(round(c.pos[1]))
            budget = p.water.carrier_speed_cells / (1.0 + float(self.S[min(y, self.n - 1), min(x, self.n - 1)]))
            c.pos, c.ridx, _ = self._advance(c.pos, c.route, c.ridx, budget)
            if c.ridx >= len(c.route):
                if c.task == "to_source":
                    src = self.sources[c.source]
                    avail = 0.0 if c.source in self.supply_cuts else src.stock_kl
                    c.load_kl = float(min(c.plan_kl, avail))
                    src.stock_kl -= c.load_kl
                    if src.kind == "vendor":
                        self.money["water_purchase"] += c.load_kl * p.profit.water_price_per_kl
                    c.task = "to_outpost"
                    c.route, c.ridx = self._leg2.get(c.idx, []), 0
                    if c.load_kl < 0.1:
                        c.task, c.outpost, c.plan_kl = "idle", None, 0.0
                        self.water_dirty = True
                elif c.task == "to_outpost":
                    o = self.outposts[c.outpost]
                    o.level_l = min(o.cap_l, o.level_l + c.load_kl * 1000.0)
                    c.task, c.outpost, c.load_kl, c.plan_kl, c.route, c.ridx = "idle", None, 0.0, 0.0, [], 0
        # worm discs and storms
        self._resolve_hazards()

    def _crew_lpt(self) -> float:
        p = self.p
        return p.harvest.crew_size * p.water.litres_per_person_day * 6.0 / p.grid.ticks_per_day * (1 - p.water.recycling_index)

    @staticmethod
    def _fly(pos: np.ndarray, target: np.ndarray, speed: float) -> tuple[np.ndarray, bool]:
        d = target - pos
        dist = float(np.hypot(*d))
        if dist <= speed:
            return target.astype(float).copy(), True
        return pos + d / dist * speed, False

    def _arrive(self, h: Harvester) -> None:
        if h.task == "to_field":
            h.task = "extracting"
            h.extract_left = self.p.harvest.work_window
            h.route, h.ridx = [], 0
        elif h.task == "to_refinery":
            self._deliver(h)
            h.task, h.route, h.ridx = "idle", [], 0
            self.harvest_dirty = True
        elif h.task == "to_depot":
            h.fuel = self.p.harvest.fuel_capacity
            h.task, h.route, h.ridx, h.depot = "idle", [], 0, None
            self.harvest_dirty = True

    def _deliver(self, h: Harvester) -> None:
        if h.cargo <= 0:
            return
        self.kpi["spice_delivered_t"] += h.cargo
        self.money["revenue"] += h.cargo * self.p.profit.spice_price
        h.cargo = 0.0
        h.field_i = None

    def _resolve_hazards(self) -> None:
        p = self.p
        g = self.rs["kills"]
        rock = self.world.terrain.rock
        R2 = p.worm.disc_radius**2
        for h in self.harvesters:
            if h.status != "ok" or h.task == "airlift":
                continue
            x, y = h.cell
            if rock[y, x]:
                continue
            for d in self.discs:
                if d["id"] in h.rolled:
                    continue
                dx, dy = h.pos[0] - d["cell"][0], h.pos[1] - d["cell"][1]
                if dx * dx + dy * dy <= R2:
                    h.rolled.add(d["id"])
                    if g.random() < p.worm.kill_prob:
                        self._lose(h, "worm")
                        break
            if h.status == "ok" and self.S[y, x] > p.environment.storm_loss_intensity:
                if g.random() < p.environment.storm_harvester_loss_prob:
                    self._lose(h, "storm")

    def _lose(self, h: Harvester, cause: str) -> None:
        h.status = "lost"
        h.lost_tick = self.tick
        h.lost_cause = cause
        h.cargo = 0.0
        self.kpi["harvesters_lost"] += 1
        self.kpi["lost_worm" if cause == "worm" else "lost_storm"] += 1
        self.money["replacement"] += self.M
        x, y = h.cell
        self._alert("critical", f"{h.name} lost to {'a worm' if cause == 'worm' else 'the storm'} at {self._cell_name(x, y)}", h.id)
        if h.rescuer is not None:
            r = self.rescuers[h.rescuer]
            r.task, r.target = "returning", None
        self.rescue_assign = [a for a in self.rescue_assign if a["harvester_id"] != h.id]
        self.harvest_dirty = True

    def _update_water(self) -> None:
        p = self.p
        wp = p.water
        hour = (self.tick % p.grid.ticks_per_day) / p.grid.ticks_per_day * 24.0
        diurnal = wp.diurnal[0] + (wp.diurnal[1] - wp.diurnal[0]) * 0.5 * (1 + math.cos(2 * math.pi * (hour - 14.0) / 24.0))
        wind = self.env.wind_speed()
        hum = self.env.humidity / max(p.climate.humidity_mean, 1e-6)
        alpha = 2.0 / 13.0
        self._net_now = np.zeros(len(self.outposts))
        for o in self.outposts:
            x, y = o.cell
            Sl = float(self.S[y, x])
            demand = o.pop * wp.litres_per_person_day / p.grid.ticks_per_day * (1 + wp.storm_demand_factor * Sl) * diurnal
            wf = float(np.clip(wind[y, x] / p.environment.wind_mean_speed, 0.5, 1.5))
            supply = o.windtrap_l * hum * wf * (1 - wp.windtrap_storm_cut if Sl > wp.windtrap_storm_level else 1.0)
            evap = o.level_l * p.climate.evaporation_per_day / p.grid.ticks_per_day
            div = 0.0
            if o.idx in self.diversions:
                div = demand * (self.diversions[o.idx][1] - 1.0)
            self._net_now[o.idx] = supply - demand - evap - div
            o.level_l = float(np.clip(o.level_l + supply - demand - evap - div, 0.0, o.cap_l))
            o.demand_ema = (1 - alpha) * o.demand_ema + alpha * (demand + div)
            o.supply_ema = (1 - alpha) * o.supply_ema + alpha * supply
            if o.level_l / o.cap_l < wp.shortage_fraction:
                self.kpi["water_shortage_hours"] += 0.25
                self.money["shortage_penalty"] += p.profit.shortage_penalty * 0.25
        for s in self.sources:
            if s.kind == "depot" and s.idx not in self.supply_cuts:
                s.stock_kl = min(s.stock_kl + wp.depot_restock_kl_per_tick, wp.depot_stock_kl[1] * 1.5)

    # ================================================================== outputs
    def kpis(self) -> dict:
        p = self.p
        ok = [h for h in self.harvesters if h.status == "ok"]
        days = [o.level_l / (o.pop * p.water.litres_per_person_day) for o in self.outposts]
        water_score = float(np.mean([min(1.0, (o.level_l / o.cap_l) / p.water.target_fraction) for o in self.outposts]))
        online = self.offline_until < self.tick
        sens_ok = float(np.mean(online & ~self.sensor_trust.quarantined)) if len(online) else 1.0
        health = 100.0 * (0.35 * len(ok) / len(self.harvesters) + 0.35 * water_score + 0.30 * sens_ok)
        return dict(self.kpi, harvesters_active=len(ok), min_water_days=float(min(days)),
                    mission_health=float(health), sensors_quarantined=int(self.sensor_trust.quarantined.sum()),
                    sensors_offline=int((~online).sum()))

    def kpis_solari(self) -> dict:
        m = self.money
        net = (m["revenue"] - m["fuel"] - m["replacement"] - m["thumpers"] - m["shortage_penalty"]
               - m["water_purchase"] - m["rescue"])
        kg = self.kpi["spice_delivered_t"] * 1000.0
        return {"revenue": m["revenue"], "fuel": m["fuel"], "replacement": m["replacement"], "thumpers": m["thumpers"],
                "water_purchase": m["water_purchase"], "shortage_penalty": m["shortage_penalty"], "rescue": m["rescue"],
                "net_profit": net,
                "harvesters_saved": self.kpi["harvesters_saved"],
                "water_per_kg": self.crew_litres / kg if kg > 0 else 0.0,
                "recycling_index": self.p.water.recycling_index}

    def entity_status(self, trust: float, quarantined: bool) -> str:
        if quarantined:
            return "quarantined"
        return "degraded" if trust < self.p.trust.release_above else "ok"

    def snapshot(self) -> dict:
        p = self.p
        ents: list[dict] = []
        T0 = p.trust.t0
        for o in self.outposts:
            ents.append({"id": o.id, "kind": "outpost", "name": o.name, "pos": list(o.cell), "trust": T0, "status": "ok",
                         "pop": o.pop, "tank_l": o.level_l, "cap_l": o.cap_l,
                         "forecast": {"p10": o.fc[0], "p50": o.fc[1], "p90": o.fc[2]}, "shortage": o.shortage_flag})
        for i, r in enumerate(self.refineries):
            tr = self.ref_trust(i)
            ents.append({"id": r.id, "kind": "refinery", "name": r.name, "pos": list(r.cell), "trust": tr,
                         "status": self.entity_status(tr, not self.ref_eligible(i))})
        for s in self.sources:
            st = "degraded" if s.idx in self.supply_cuts else "ok"
            ents.append({"id": s.id, "kind": s.kind, "name": s.name, "pos": list(s.cell), "trust": s.trust, "status": st,
                         "stock_kl": s.stock_kl})
        for b in self.world.by_kind("broker"):
            ents.append({"id": b.id, "kind": "broker", "name": b.name, "pos": list(b.cell), "trust": T0, "status": "ok"})
        for h in self.harvesters:
            ents.append({"id": h.id, "kind": "harvester", "name": h.name, "pos": [float(h.pos[0]), float(h.pos[1])],
                         "trust": T0, "status": "lost" if h.status == "lost" else "ok", "task": h.task,
                         "route": [list(c) for c in h.remaining_route()],
                         "cargo_t": h.cargo, "fuel": h.fuel / p.harvest.fuel_capacity,
                         "field": int(h.field_i) if h.field_i is not None else None,
                         "dest": self.refineries[h.dest].id if h.dest is not None else None,
                         "replanned_at": h.replanned_at, "lost_cause": h.lost_cause})
        for c in self.carriers:
            ents.append({"id": c.id, "kind": "carrier", "name": c.name, "pos": [float(c.pos[0]), float(c.pos[1])],
                         "trust": T0, "status": "ok", "task": c.task, "load_kl": c.load_kl,
                         "route": [list(x) for x in c.route[c.ridx:]]})
        online = self.offline_until < self.tick
        for i, s in enumerate(self.world.sensors):
            tr = float(self.sensor_trust.T[i])
            q = bool(self.sensor_trust.quarantined[i]) and self.policy.use_trust
            st = "offline" if not online[i] else self.entity_status(tr, q)
            ents.append({"id": s.id, "kind": "sensor", "name": s.name, "pos": list(s.cell), "trust": tr, "status": st,
                         "reading": float(self.readings[i]), "consistency": float(self.consistency[i]),
                         "z": float(self.sensor_z[i]), "flagged": bool(self.sensor_flag[i])})
        for r in self.rescuers:
            ents.append({"id": r.id, "kind": "rescuer", "name": r.name, "pos": [float(r.pos[0]), float(r.pos[1])],
                         "trust": T0, "status": "ok", "task": r.task,
                         "target": self.harvesters[r.target].id if r.target is not None else None})
        shipments = [{"from": self.sources[c.source].id, "to": self.outposts[c.outpost].id,
                      "kl": c.load_kl if c.task == "to_outpost" else c.plan_kl, "carrier": c.id, "phase": c.task,
                      "route": [list(x) for x in c.route[c.ridx:]]}
                     for c in self.carriers if c.task != "idle" and c.outpost is not None]
        return {
            "service": "world",
            "tick": self.tick,
            "ticks_total": self.ticks_total,
            "sim_time": self.tick * p.grid.tick_minutes,
            "speed": self.speed,
            "policy": self.policy.name,
            "seed": self.seed,
            "preset": {"name": self.preset.name, "aliases": self.preset.aliases(), "hazard": self.preset.hazard.label,
                       "currency": self.preset.currency},
            "risk_b64": b64_grid(self.R),
            "risk_hi_b64": b64_grid(self.R_hi),
            "storm_b64": b64_grid(self.S),
            "entities": ents,
            "hotspots": self.hotspots,
            "shipments": shipments,
            "alerts": list(self.alerts),
            "kpis": self.kpis(),
            "kpis_solari": self.kpis_solari(),
            "active_events": self.active_events,
            "worm_events": [list(e) for e in self.events_now],
            "storms": [{"id": s.id, "cx": s.cx, "cy": s.cy, "radius": s.radius, "intensity": s.peak * s.envelope()}
                       for s in self.env.storms],
            "thumpers": self.thumpers,
            "rescue": {"assignments": self.rescue_assign, "unsaved": self.rescue_unsaved},
            "pareto": self.pareto,
            "imputed_cells": [list(c) for c in self.imputed],
            "sensor_sites": self.sensor_sites,
            "assumptions": {"spice_price": p.profit.spice_price, "machine_value": self.M, "gamma": self.gamma,
                            "c_fuel": p.profit.c_fuel, "recycling_index": p.water.recycling_index,
                            "thumper_cost": p.thumper.cost, "shortage_penalty_per_hour": p.profit.shortage_penalty},
            "model": {"risk": "stub" if self.risk_model.is_stub else "hgb+isotonic",
                      "water": "stub" if self.water_model.is_stub else "quantile-hgb+cqr"},
        }

    def world_static(self) -> dict:
        t = self.world.terrain
        return {
            "service": "world",
            "seed": self.seed,
            "size": self.n,
            "cell_km": self.p.grid.cell_km,
            "tick_minutes": self.p.grid.tick_minutes,
            "elevation_b64": b64_grid(t.elevation),
            "dune_b64": b64_grid(t.dune),
            "rock_b64": b64_grid(t.rock.astype(float)),
            "spice_b64": b64_grid(t.spice),
            "fields": [{"index": i, "cell": [int(x), int(y)], "stock_t": float(t.field_stock[i]),
                        "spice": float(self.fields_spice[i])} for i, (x, y) in enumerate(t.fields)],
            "roster": [{"id": e.id, "kind": e.kind, "name": e.name, "cell": list(e.cell)} for e in self.world.all_entities()],
            "preset": {"name": self.preset.name, "title": self.preset.title, "aliases": self.preset.aliases(),
                       "hazard": self.preset.hazard.model_dump(), "resource": self.preset.resource.model_dump(),
                       "currency": self.preset.currency, "modules": self.preset.modules.model_dump()},
        }

    def explain(self, entity_id: str) -> dict:
        ids = [s.id for s in self.world.sensors]
        if entity_id in ids:
            i = ids.index(entity_id)
            reasons = []
            if self.sensor_flag[i]:
                reasons.append("spoof_pattern")
            if self.consistency[i] < 0.5:
                reasons.append("disagrees_with_neighbours")
            if self.offline_until[i] >= self.tick:
                reasons.append("offline_buried")
            return {"id": entity_id, "kind": "sensor", "trust": float(self.sensor_trust.T[i]),
                    "trust_history": self.sensor_trust.history[i][-96:], "consistency": float(self.consistency[i]),
                    "z": float(self.sensor_z[i]), "quarantined": bool(self.sensor_trust.quarantined[i]),
                    "reasons": reasons,
                    "neighbours": [self.world.sensors[j].id for j in self.checker.nb[i]]}
        for h in self.harvesters:
            if h.id == entity_id:
                return {"id": h.id, "kind": "harvester", "task": h.task, "status": h.status, "cargo_t": h.cargo,
                        "fuel": h.fuel, "field": h.field_i, "replanned_at": h.replanned_at, "lost_tick": h.lost_tick,
                        "lost_cause": h.lost_cause}
        return {"id": entity_id, "detail": "not a world-service entity (trust history for counterparties is in the integrity service)"}
