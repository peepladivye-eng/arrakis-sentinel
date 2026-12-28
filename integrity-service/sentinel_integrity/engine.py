"""Tick loop: generate, record, screen, update trust, settle escrow, verify."""
from .config import entity_ids, params
from .detectors import Detectors
from .generator import Generator
from .ledger import Ledger
from .trust import TrustStore

POLICIES = ("baseline", "sentinel_no_trust", "sentinel_full")


class Engine:
    def __init__(self, seed: int = 2027, policy: str = "sentinel_full", events: list | None = None,
                 random_fraud: bool = True):
        if policy not in POLICIES:
            raise ValueError(f"unknown policy {policy}")
        self.p, self.seed, self.policy, self.events = params(), seed, policy, events or []
        ids = entity_ids()
        self.gen = Generator(seed, self.p, ids, random_fraud)
        self.det, self.ledger = Detectors(self.p), Ledger()
        self.trust = TrustStore([i for k, v in ids.items() if k in
                                 ("outpost", "refinery", "depot", "vendor", "broker", "harvester") for i in v],
                                self.p["trust"])
        self.tick = 0  # first step is tick 1, like the world service
        self.held: list[dict] = []
        self.escrow = {"released": 0, "frozen": 0}
        self.fraud_loss = 0.0
        self.blocked: set[str] = set()
        self.alerts: list[dict] = []
        self.flagged: list[str] = []
        self.first_bad: int | None = None
        self.history: dict[str, list[float]] = {}

    def alert(self, severity: str, text: str, entity_id: str | None = None) -> None:
        self.alerts.append({"id": f"A{len(self.alerts)}", "tick": self.tick, "severity": severity,
                            "text": text, "entity_id": entity_id})

    def inject(self, kind: str, args: dict, at: int | None = None) -> None:
        if kind == "fraud_burst":
            for pattern in args.get("patterns", ["phantom_harvest"]):
                self.gen.inject(pattern, self.tick + 1 if at is None else at)
        elif kind == "ledger_tamper":
            if not self.ledger.blocks:
                raise ValueError("ledger is empty")
            i = min(int(args.get("block", len(self.ledger.blocks) - 1)), len(self.ledger.blocks) - 1)
            self.edit(i, 0, "amount_solari", 1.0)
        else:
            raise ValueError(f"not owned by the integrity service: {kind}")

    def edit(self, block: int, tx: int, field: str, value) -> None:
        if not (0 <= block < len(self.ledger.blocks) and 0 <= tx < len(self.ledger.blocks[block]["txs"])):
            raise ValueError("no such block or transaction")
        if field not in ("amount_solari", "quantity", "unit_price", "from_id", "to_id"):
            raise ValueError("field cannot be edited")
        self.ledger.tamper(block, tx, field, value)

    def acknowledge(self) -> None:
        while (i := self.ledger.verify()) is not None:
            self.ledger.restore(i)
        self.first_bad = None

    def _suspect(self, t: dict) -> str:
        first = (self.det.reasons(t["id"]) or [""])[0]
        payer_side = ("fuel_mismatch", "water_balance", "wash_cycle", "ring")
        return t["from_id"] if first in payer_side else t["to_id"]

    def step(self) -> None:
        self.tick += 1
        full = self.policy == "sentinel_full"
        for e in self.events:
            if e["tick"] == self.tick:
                self.inject(e["type"], e.get("params", {}), at=self.tick)
        txs, telemetry = self.gen.step(self.tick)
        self.ledger.append(self.tick, txs, telemetry)

        evidence: dict[str, float] = {}
        if self.policy != "baseline":
            flag = self.p["fraud"]["flag"]
            for tx_id in self.det.process(self.tick, txs, telemetry):
                s = self.det.score(tx_id)
                if s >= flag:
                    who = self._suspect(self.det.txs[tx_id])
                    evidence[who] = max(evidence.get(who, 0.0), s)
                    if tx_id not in self.flagged:
                        self.flagged.append(tx_id)
                        self.alert("warn", f"Flagged {tx_id}: {', '.join(self.det.reasons(tx_id))}", who)

        bad = self.ledger.verify()
        if bad is not None:
            for who in self.ledger.altered_owners(bad):
                evidence[who] = 1.0
            if self.first_bad != bad:
                self.alert("critical", f"Ledger break at block {bad}")
        self.first_bad = bad

        if full:
            was = set(self.trust.quarantined)
            self.trust.update(evidence)
            for i in sorted(self.trust.quarantined - was):
                self.alert("critical", f"{i} quarantined", i)
        for i, v in self.trust.trust.items():
            self.history.setdefault(i, []).append(round(v, 4))

        # sales wait one tick in escrow; everything else settles now
        due, self.held = self.held, []
        for t in txs:
            if full and t["type"] == "spice_sale":
                self.held.append(t)
            else:
                due.append(t)
        for t in due:
            self._settle(t)

    def _settle(self, t: dict) -> None:
        full = self.policy == "sentinel_full"
        stop = full and (self.det.score(t["id"]) >= self.p["fraud"]["auto_hold"]
                         or {t["from_id"], t["to_id"]} & self.trust.quarantined)
        if full and t["type"] == "spice_sale":
            mismatch = max(self.det.parts[t["id"]].get(k, 0.0) for k in ("quantity_mismatch", "mass_balance"))
            stop = stop or mismatch >= 0.5
            self.escrow["frozen" if stop else "released"] += 1
        if stop:
            self.blocked.add(t["id"])
        elif t["id"] in self.gen.truth:
            self.fraud_loss += t["amount_solari"]

    def snapshot(self) -> dict:
        last = self.ledger.blocks[-1] if self.ledger.blocks else None
        flagged = [{**{k: self.det.txs[i][k] for k in ("id", "tick", "type", "from_id", "to_id", "amount_solari")},
                    "score": round(self.det.score(i), 3), "reasons": self.det.reasons(i),
                    "held": i in self.blocked} for i in self.flagged[-20:]]
        return {
            "service": "integrity", "tick": self.tick, "seed": self.seed, "policy": self.policy,
            "entities": [{"id": i, "trust": round(v, 4),
                          "status": "quarantined" if i in self.trust.quarantined else "ok" if v >= 0.6 else "degraded"}
                         for i, v in self.trust.trust.items()],
            "flagged_tx": flagged, "alerts": self.alerts[-24:],
            "ledger_head": {"index": last["index"] if last else -1, "hash": last["hash"] if last else "",
                            "ok": self.first_bad is None, "first_bad": self.first_bad},
            "chain": [{"index": b["index"], "hash": b["hash"][:12],
                       "ok": self.first_bad is None or b["index"] < self.first_bad} for b in self.ledger.blocks[-12:]],
            "kpis": {"fraud_loss": round(self.fraud_loss, 2), "flagged": len(self.flagged),
                     "blocked": len(self.blocked), "escrow_held": len(self.held),
                     "escrow_released": self.escrow["released"], "escrow_frozen": self.escrow["frozen"]},
        }
