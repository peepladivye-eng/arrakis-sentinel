"""REST + WebSocket on :8002. Role checks are a demonstration, not authentication."""
import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from . import schemas, tape
from .config import ROOT
from .engine import Engine
from .fraud import PATTERNS


class Session:
    def __init__(self):
        s = tape.scenario()
        self.seed, self.policy, self.events = s["seed"], "sentinel_full", s["events"]
        self.ticks = s["ticks"]
        self.playing, self.speed = False, 1
        self.reset()

    def reset(self, to: int = 0):
        """Replays the same seed and scripted events up to tick `to`. Manual injects are dropped."""
        self.engine = Engine(self.seed, self.policy, self.events, random_fraud=False)  # same data as the tapes
        for _ in range(to):
            self.step()

    def step(self):
        """One tick, stopping at the end of the scenario."""
        if self.engine.tick >= self.ticks:
            self.playing = False
        else:
            self.engine.step()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.s = Session()

    async def clock():
        while True:
            s = app.state.s
            if s.playing:
                s.step()
            await asyncio.sleep(0.25 / s.speed)

    task = asyncio.create_task(clock())
    yield
    task.cancel()


DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def get_cors_origins() -> list[str]:
    extra = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    return list(dict.fromkeys([*DEFAULT_CORS_ORIGINS, *extra]))


app = FastAPI(title="Arrakis Sentinel integrity service", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*", "X-Role"],
)
LOG = ROOT / "artifacts" / "action_log.sqlite"


def log(role: str, action: str, detail: dict, tick: int) -> None:
    LOG.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(LOG)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS actions(tick INT, role TEXT, action TEXT, detail TEXT)")
        db.execute("INSERT INTO actions VALUES(?,?,?,?)", (tick, role, action, json.dumps(detail)))
    db.close()


def planner(x_role: str = Header("field_crew")) -> str:
    if x_role != "planner":
        raise HTTPException(403, "planner role required")
    return x_role


def bad(e: Exception):
    raise HTTPException(422, str(e))


@app.get("/")
@app.get("/api/health")
def health():
    return {"status": "ok", "tick": app.state.s.engine.tick}


@app.get("/api/state", response_model=schemas.Snapshot)
def state():
    return app.state.s.engine.snapshot()


@app.post("/api/control")
async def control(c: schemas.Control, role: str = Depends(planner)):
    s = app.state.s
    try:
        if c.action in ("play", "pause"):
            s.playing = c.action == "play"
        elif c.action == "step":
            s.playing = False
            for _ in range(min(int(c.value or 1), 672)):
                s.step()
        elif c.action == "speed":
            s.speed = max(1, min(int(c.value), 8))
        elif c.action == "set_policy":
            s.playing = False
            previous, s.policy = s.policy, str(c.value)
            try:
                s.reset(s.engine.tick)
            except ValueError:
                s.policy = previous
                raise
        elif c.action == "set_seed":
            s.seed = int(c.value)
            s.playing = False
            s.reset()
        else:
            if c.action == "reset":
                s.playing = False
            s.reset(max(0, min(int(c.value or 0), s.ticks)))
    except (ValueError, TypeError) as e:
        bad(e)
    log(role, c.action, {"value": c.value}, s.engine.tick)
    return {"status": "ok", "tick": s.engine.tick}


@app.post("/api/inject")
async def inject(i: schemas.Inject, role: str = Depends(planner)):
    eng = app.state.s.engine
    try:
        if any(p not in PATTERNS for p in i.params.get("patterns", [])):
            raise ValueError(f"patterns must be among {PATTERNS}")
        eng.inject(i.type, i.params)
    except (ValueError, TypeError) as e:
        bad(e)
    log(role, i.type, i.params, eng.tick)
    return {"status": "ok"}


@app.get("/api/ledger")
def ledger(start: int = 0, limit: int = 20):
    return app.state.s.engine.ledger.blocks[max(start, 0):max(start, 0) + min(max(limit, 0), 100)]


@app.post("/api/ledger/verify")
def verify():
    return {"first_bad": app.state.s.engine.ledger.verify()}


@app.post("/api/ledger/edit")
async def edit(e: schemas.Edit, role: str = Depends(planner)):
    eng = app.state.s.engine
    try:
        eng.edit(e.block, e.tx, e.field, e.value)
    except ValueError as err:
        bad(err)
    first_bad = eng.ledger.verify()
    if first_bad is not None and first_bad != eng.first_bad:
        # Reflect a manual edit in snapshots straight away, even while the sim is paused.
        eng.alert("critical", f"Ledger break at block {first_bad}")
    eng.first_bad = first_bad
    log(role, "ledger_edit", e.model_dump(), eng.tick)
    return {"first_bad": first_bad}


@app.post("/api/ledger/acknowledge")
async def acknowledge(role: str = Depends(planner)):
    eng = app.state.s.engine
    eng.acknowledge()
    log(role, "ledger_acknowledge", {}, eng.tick)
    return {"first_bad": None}


@app.get("/api/explain/{entity_id}")
def explain(entity_id: str):
    eng = app.state.s.engine
    if entity_id not in eng.trust.trust:
        raise HTTPException(404, "unknown entity")
    mine = [f for f in eng.snapshot()["flagged_tx"] if entity_id in (f["from_id"], f["to_id"])]
    return {"id": entity_id, "history": eng.history.get(entity_id, [])[-96:], "flagged": mine}


@app.get("/api/actions")
def actions(x_role: str = Header("field_crew")):
    if x_role not in ("auditor", "planner"):
        raise HTTPException(403, "auditor role required")
    if not LOG.exists():
        return []
    db = sqlite3.connect(LOG)
    rows = db.execute("SELECT tick, role, action, detail FROM actions ORDER BY rowid DESC LIMIT 100").fetchall()
    db.close()
    return [{"tick": t, "role": r, "action": a, "detail": json.loads(d)} for t, r, a, d in rows]


@app.get("/api/eval")
def evaluation():
    return {p.stem: json.loads(p.read_text()) for p in (ROOT / "artifacts" / "eval").glob("*.json")}


@app.get("/api/tapes")
def tapes():
    return sorted(p.name.removesuffix(".json.gz") for p in tape.TAPES.glob("*.json.gz"))


@app.get("/api/tapes/{name}")
def get_tape(name: str):
    if name not in tapes():
        raise HTTPException(404, "no such tape")
    return FileResponse(tape.TAPES / f"{name}.json.gz", media_type="application/gzip")


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    sent = None
    try:
        while True:
            eng = app.state.s.engine
            key = (id(eng), eng.tick, eng.ledger.verify())
            if key != sent:
                await sock.send_json({"type": "snapshot", "data": eng.snapshot()})
                sent = key
            await asyncio.sleep(0.125)
    except WebSocketDisconnect:
        pass
