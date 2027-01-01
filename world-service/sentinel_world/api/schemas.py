"""World-service contract: the only definition of the data shape (pydantic v2).

The frontend generates TypeScript from the OpenAPI document
(scripts/export_schema.py writes artifacts/schema/openapi.json).
Grids are base64 of uint8 (value = round(x * 255)), row-major, index = y * 64 + x.
Positions are float cell coordinates, origin top-left, x right, y down.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PolicyName = Literal["baseline", "sentinel_no_trust", "sentinel_full", "collect"]
EntityKind = Literal["outpost", "refinery", "depot", "vendor", "broker", "harvester", "carrier", "sensor", "rescuer"]
EntityStatus = Literal["ok", "degraded", "quarantined", "lost", "offline"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Forecast(Strict):
    p10: float
    p50: float
    p90: float


class Entity(Strict):
    id: str
    kind: EntityKind
    name: str
    pos: list[float]
    trust: float = Field(ge=0, le=1)
    status: EntityStatus
    # outpost
    pop: int | None = None
    tank_l: float | None = None
    cap_l: float | None = None
    forecast: Forecast | None = None
    shortage: bool | None = None
    # depot / vendor
    stock_kl: float | None = None
    # harvester / carrier / rescuer
    task: str | None = None
    route: list[list[int]] | None = None
    cargo_t: float | None = None
    fuel: float | None = None
    field: int | None = None
    dest: str | None = None
    replanned_at: int | None = None
    lost_cause: str | None = None
    load_kl: float | None = None
    target: str | None = None
    # sensor
    reading: float | None = None
    consistency: float | None = None
    z: float | None = None
    flagged: bool | None = None


class Hotspot(Strict):
    cell: list[int]
    p: float
    r: float
    eta_ticks: int
    drivers: list[str]
    label: str


class Shipment(Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: str = Field(alias="from")
    to: str
    kl: float
    carrier: str
    phase: str
    route: list[list[int]]


class Alert(Strict):
    id: str
    severity: Literal["info", "warn", "critical"]
    text: str
    entity_id: str | None
    tick: int


class Kpis(Strict):
    spice_delivered_t: float
    harvesters_lost: int
    lost_worm: int
    lost_storm: int
    water_shortage_hours: float
    harvesters_saved: int
    thumpers_deployed: int
    spoofs_caught: int
    replans_risk: int
    worm_events: int
    strandings: int
    harvesters_active: int
    min_water_days: float
    mission_health: float
    sensors_quarantined: int
    sensors_offline: int


class KpisSolari(Strict):
    revenue: float
    fuel: float
    replacement: float
    thumpers: float
    water_purchase: float
    shortage_penalty: float
    rescue: float
    net_profit: float
    harvesters_saved: int
    water_per_kg: float
    recycling_index: float


class ActiveEvent(Strict):
    id: str
    type: str
    params: dict[str, Any]
    start: int
    end: int
    target: str | None
    scripted: bool


class Storm(Strict):
    id: int
    cx: float
    cy: float
    radius: float
    intensity: float


class Thumper(Strict):
    id: str
    cell: list[int]
    ticks_left: int
    saving: float | None


class RescueAssignment(Strict):
    rescuer_id: str
    harvester_id: str
    eta: int
    tick: int


class Unsaved(Strict):
    harvester_id: str
    shortfall_ticks: int


class Rescue(Strict):
    assignments: list[RescueAssignment]
    unsaved: list[Unsaved]


class ParetoWeights(Strict):
    beta: float
    profit: float


class ParetoPlan(Strict):
    weights: ParetoWeights
    exp_tonnes: float
    exp_loss: float
    water_use: float
    selected: bool


class SensorSite(Strict):
    cell: list[int]
    gain: float


class PresetInfo(Strict):
    name: str
    aliases: dict[str, str]
    hazard: str
    currency: str


class Assumptions(Strict):
    spice_price: float
    machine_value: float
    gamma: float
    c_fuel: float
    recycling_index: float
    thumper_cost: float
    shortage_penalty_per_hour: float


class ModelInfo(Strict):
    risk: str
    water: str


class Snapshot(Strict):
    service: Literal["world"]
    tick: int
    ticks_total: int = Field(description="Length of the running scenario in ticks (288 for the demo)")
    sim_time: int
    speed: int
    policy: PolicyName
    seed: int
    preset: PresetInfo
    risk_b64: str
    risk_hi_b64: str
    storm_b64: str
    entities: list[Entity]
    hotspots: list[Hotspot]
    shipments: list[Shipment]
    alerts: list[Alert]
    kpis: Kpis
    kpis_solari: KpisSolari
    active_events: list[ActiveEvent]
    worm_events: list[list[int]]
    storms: list[Storm]
    thumpers: list[Thumper]
    rescue: Rescue
    pareto: list[ParetoPlan]
    imputed_cells: list[list[int]]
    sensor_sites: list[SensorSite]
    assumptions: Assumptions
    model: ModelInfo


class FieldInfo(Strict):
    index: int
    cell: list[int]
    stock_t: float
    spice: float


class RosterEntry(Strict):
    id: str
    kind: str
    name: str
    cell: list[int]


class WorldStatic(Strict):
    service: Literal["world"]
    seed: int
    size: int
    cell_km: float
    tick_minutes: int
    elevation_b64: str
    dune_b64: str
    rock_b64: str
    spice_b64: str
    fields: list[FieldInfo]
    roster: list[RosterEntry]
    preset: dict[str, Any]


class TapeMeta(Strict):
    model_config = ConfigDict(extra="allow")
    seed: int
    policy: str
    ticks: int
    tape_hash: str
    service: Literal["world"] = "world"


# ---------------------------------------------------------------- requests
class ControlRequest(Strict):
    action: Literal["play", "pause", "step", "speed", "reset", "set_policy", "set_seed", "set_preset", "set_scenario",
                    "seek"]
    value: Any | None = None


class InjectRequest(Strict):
    type: Literal["storm_front", "worm_surge", "sensor_spoof", "water_diversion", "supply_cut", "fraud_burst",
                  "ledger_tamper"]
    params: dict[str, Any] = Field(default_factory=dict)


class ThumperRequest(Strict):
    cell: list[int] | None = None
    auto: bool = False


class ParetoSelect(Strict):
    beta: float
    profit: float


class CounterpartyTrust(Strict):
    """Optional feed from the integrity service: counterparty trust in [0, 1] by entity id."""
    trust: dict[str, float]


class ControlResponse(Strict):
    model_config = ConfigDict(extra="allow")
    status: str
    tick: int
    playing: bool
    speed: int
    policy: str
    seed: int
