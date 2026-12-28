"""The data contract for the frontend."""
from typing import Literal

from pydantic import BaseModel

Policy = Literal["baseline", "sentinel_no_trust", "sentinel_full"]


class Entity(BaseModel):
    id: str
    trust: float
    status: Literal["ok", "degraded", "quarantined"]


class FlaggedTx(BaseModel):
    id: str
    tick: int
    type: str
    from_id: str
    to_id: str
    amount_solari: float
    score: float
    reasons: list[str]
    held: bool


class Alert(BaseModel):
    id: str
    tick: int
    severity: Literal["info", "warn", "critical"]
    text: str
    entity_id: str | None


class LedgerHead(BaseModel):
    index: int
    hash: str
    ok: bool
    first_bad: int | None


class Block(BaseModel):
    index: int
    hash: str
    ok: bool


class Kpis(BaseModel):
    fraud_loss: float
    flagged: int
    blocked: int
    escrow_held: int
    escrow_released: int
    escrow_frozen: int


class Snapshot(BaseModel):
    service: Literal["integrity"]
    tick: int
    seed: int
    policy: Policy
    entities: list[Entity]
    flagged_tx: list[FlaggedTx]
    alerts: list[Alert]
    ledger_head: LedgerHead
    chain: list[Block]
    kpis: Kpis


class Control(BaseModel):
    action: Literal["play", "pause", "step", "reset", "seek", "set_policy", "set_seed", "speed"]
    value: int | str | None = None


class Inject(BaseModel):
    type: Literal["fraud_burst", "ledger_tamper"]
    params: dict = {}


class Edit(BaseModel):
    block: int
    tx: int
    field: str
    value: float | str
