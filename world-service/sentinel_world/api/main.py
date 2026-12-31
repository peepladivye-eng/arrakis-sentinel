"""World service API: REST + WebSocket (FastAPI). Run: uvicorn sentinel_world.api.main:app --port 8001

The Python engine is the source of truth; the browser only renders. The same
snapshots come from the live socket or from a recorded tape.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from ..config import ARTIFACTS, Params, list_presets
from ..sim.engine import Engine
from ..sim.events import load_scenario
from ..sim.replay import blackbox
from .schemas import (
    ControlRequest,
    ControlResponse,
    CounterpartyTrust,
    InjectRequest,
    ParetoSelect,
    Snapshot,
    ThumperRequest,
    WorldStatic,
)

PARAMS = Params.load()
TICKS_PER_SECOND_AT_1X = 4


class Session:
    """One live simulation shared by all connected clients."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.playing = False
        self.speed = 1
        self.scenario_name: str | None = "scenario_demo"
        self.preset = "arrakis"
        self.frames: deque = deque(maxlen=PARAMS.grid.run_ticks + 1)
        self.reset(policy="sentinel_full", seed=None)

    def _scenario(self) -> tuple[int, list[dict] | str | None, int]:
        if self.scenario_name:
            sc = load_scenario(self.scenario_name)
            events = [e for e in sc["events"] if e.get("owner", "world") == "world"]
            return int(sc["seed"]), events, int(sc["ticks"])
        return PARAMS.seeds.demo, "auto", PARAMS.grid.run_ticks

    def reset(self, policy: str | None = None, seed: int | None = None) -> None:
        with self.lock:
            sc_seed, events, ticks = self._scenario()
            self.seed = int(seed) if seed is not None else sc_seed
            self.policy = policy or getattr(self, "policy", "sentinel_full")
            self.engine = Engine(self.seed, self.policy, preset=self.preset, scenario=events, ticks=ticks)
            self.engine.speed = self.speed
            self.frames.clear()
            self.latest = self.engine.snapshot()
            self.frames.append(self.latest)

    def step(self) -> dict:
        with self.lock:
            if self.engine.tick >= self.engine.ticks_total:
                self.playing = False
                return self.latest
            self.latest = self.engine.step()
            self.latest["speed"] = self.speed
            self.frames.append(self.latest)
            return self.latest

    def status(self, msg: str = "ok", **extra: Any) -> dict:
        return {"status": msg, "tick": self.engine.tick, "playing": self.playing, "speed": self.speed,
                "policy": self.policy, "seed": self.seed, **extra}


SESSION: Session | None = None
CLIENTS: set[WebSocket] = set()


def session() -> Session:
    global SESSION
    if SESSION is None:
        SESSION = Session()
    return SESSION


async def _broadcast(msg: dict) -> None:
    if not CLIENTS:
        return
    text = json.dumps(msg, separators=(",", ":"))
    dead = []
    for ws in list(CLIENTS):
        try:
            await ws.send_text(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        CLIENTS.discard(ws)


async def _runner() -> None:
    """Advance the live session at speed x 4 ticks/s; send at most 8 snapshots per second."""
    min_send = 1.0 / PARAMS.api.max_rate_hz
    last_send = 0.0
    while True:
        s = session()
        if s.playing:
            t0 = time.perf_counter()
            await asyncio.to_thread(s.step)
            now = time.perf_counter()
            if now - last_send >= min_send or not s.playing:
                await _broadcast({"type": "snapshot", "data": s.latest})
                last_send = now
            delay = 1.0 / (TICKS_PER_SECOND_AT_1X * s.speed) - (time.perf_counter() - t0)
            await asyncio.sleep(max(0.0, delay))
        else:
            await asyncio.sleep(0.05)


@asynccontextmanager
async def lifespan(_: FastAPI):
    session()
    task = asyncio.create_task(_runner())
    yield
    task.cancel()


def _cors_origins() -> list[str]:
    defaults = [o.rstrip("/") for o in PARAMS.api.cors_origins]
    extra = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    return list(dict.fromkeys([*defaults, *extra]))


app = FastAPI(title="Arrakis Sentinel - world service", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*", "X-Role"],
)


@app.get("/")
@app.get("/api/health")
def health() -> dict:
    s = session()
    return {"service": "world", "ok": True, "tick": s.engine.tick, "model": s.latest["model"]}


@app.get("/api/world", response_model=WorldStatic)
def world() -> dict:
    return session().engine.world_static()


@app.get("/api/state", response_model=Snapshot, response_model_by_alias=True)
def state() -> dict:
    return session().latest


def _control(req: ControlRequest) -> dict:
    s = session()
    a, v = req.action, req.value
    if a == "play":
        s.playing = True
    elif a == "pause":
        s.playing = False
    elif a == "step":
        s.playing = False
        for _ in range(int(v or 1)):
            s.step()
    elif a == "speed":
        if int(v) not in (1, 2, 4, 8):
            raise HTTPException(422, "speed must be 1, 2, 4 or 8")
        s.speed = int(v)
    elif a == "reset":
        s.playing = False
        s.reset()
    elif a == "set_policy":
        if v not in ("baseline", "sentinel_no_trust", "sentinel_full"):
            raise HTTPException(422, "unknown policy")
        target = s.engine.tick
        s.playing = False
        s.reset(policy=str(v))
        for _ in range(target):           # same seed, same events: replay to the same tick
            s.step()
    elif a == "set_seed":
        s.playing = False
        s.scenario_name = None
        s.reset(seed=int(v))
    elif a == "set_preset":
        if v not in list_presets():
            raise HTTPException(422, f"unknown preset; choose from {list_presets()}")
        s.preset = str(v)
        s.playing = False
        s.reset()
    elif a == "set_scenario":
        s.scenario_name = str(v) if v else None
        s.playing = False
        s.reset()
    elif a == "seek":
        target = int(v)
        if target < s.engine.tick:
            s.reset()
        while s.engine.tick < target and s.engine.tick < s.engine.ticks_total:
            s.step()
    return s.status()


@app.post("/api/control", response_model=ControlResponse)
async def control(req: ControlRequest) -> dict:
    out = await asyncio.to_thread(_control, req)
    await _broadcast({"type": "snapshot", "data": session().latest})
    return out


@app.post("/api/inject")
async def inject(req: InjectRequest) -> dict:
    s = session()
    with s.lock:
        try:
            res = s.engine.inject(req.type, req.params)
        except (ValueError, KeyError) as e:
            raise HTTPException(422, str(e)) from e
    await _broadcast({"type": "event", "data": res})
    return res


@app.get("/api/explain/{entity_id}")
def explain(entity_id: str) -> dict:
    return session().engine.explain(entity_id)


@app.get("/api/eval")
def eval_results() -> dict:
    out = {}
    for name in ("risk", "water", "storm", "ablation", "calibration", "training"):
        f = ARTIFACTS / "eval" / f"{name}.json"
        if f.exists():
            out[name] = json.loads(f.read_text())
    return out


@app.get("/api/tapes")
def tapes() -> list[dict]:
    out = []
    for f in sorted((ARTIFACTS / "tapes").glob("*.json.gz")):
        meta_f = f.with_suffix("").with_suffix(".meta.json")
        meta = json.loads(meta_f.read_text()) if meta_f.exists() else {}
        out.append({"name": f.name.replace(".json.gz", ""), "bytes": f.stat().st_size, **meta})
    return out


@app.get("/api/tapes/{name}")
def tape(name: str) -> FileResponse:
    f = ARTIFACTS / "tapes" / f"{name}.json.gz"
    if not f.exists() or "/" in name or ".." in name:
        raise HTTPException(404, "tape not found")
    return FileResponse(f, media_type="application/gzip", filename=f.name)


@app.post("/api/thumper")
def thumper(req: ThumperRequest) -> dict:
    s = session()
    with s.lock:
        if req.auto:
            recs = s.engine.recommend_thumpers()
            if not recs:
                return {"status": "none", "detail": "no placement saves more than it costs"}
            return {"status": "ok", "deployed": [s.engine.deploy_thumper(tuple(r["cell"]), r["saving"]) for r in recs]}
        if not req.cell:
            raise HTTPException(422, "give a cell or auto: true")
        return s.engine.deploy_thumper(tuple(req.cell))


@app.get("/api/thumper/recommend")
def thumper_recommend() -> list[dict]:
    s = session()
    with s.lock:
        return s.engine.recommend_thumpers()


@app.post("/api/pareto/select")
def pareto_select(req: ParetoSelect) -> dict:
    s = session()
    with s.lock:
        s.engine.select_pareto(req.beta, req.profit)
    return s.status()


@app.get("/api/replay/{harvester_id}")
def replay(harvester_id: str) -> dict:
    s = session()
    with s.lock:
        return blackbox(list(s.frames), harvester_id)


@app.post("/api/trust/counterparty")
def counterparty_trust(req: CounterpartyTrust) -> dict:
    """Optional: the integrity service (or a replayed integrity tape) may push counterparty trust here."""
    s = session()
    with s.lock:
        for k, v in req.trust.items():
            s.engine.counterparty_trust[k] = float(min(1.0, max(0.0, v)))
            for src in s.engine.sources:
                if src.id == k:
                    src.trust = float(v)
        s.engine.harvest_dirty = s.engine.water_dirty = True
    return {"status": "ok", "count": len(req.trust)}


@app.get("/api/presets")
def presets() -> list[str]:
    return list_presets()


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    CLIENTS.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "snapshot", "data": session().latest}, separators=(",", ":")))
        while True:
            msg = json.loads(await ws.receive_text())
            kind = msg.get("type")
            try:
                if kind == "control":
                    out = await asyncio.to_thread(_control, ControlRequest(action=msg["action"], value=msg.get("value")))
                    await ws.send_text(json.dumps({"type": "ack", "data": out}))
                    await _broadcast({"type": "snapshot", "data": session().latest})
                elif kind == "inject":
                    res = session().engine.inject(msg["event"], msg.get("params"))
                    await _broadcast({"type": "event", "data": res})
                else:
                    await ws.send_text(json.dumps({"type": "error", "data": f"unknown message type {kind}"}))
            except (HTTPException, ValueError, KeyError) as e:
                await ws.send_text(json.dumps({"type": "error", "data": str(getattr(e, "detail", e))}))
    except WebSocketDisconnect:
        pass
    finally:
        CLIENTS.discard(ws)
