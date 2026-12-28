"""Transactions backed by telemetry, with optional injected fraud.

A harvester stands for its crew. `ref_id` links a transaction to its physical record.
"""
import zlib

import numpy as np

from . import fraud

TYPES = ("spice_sale", "water_purchase", "fuel_purchase", "wage")


class Generator:
    def __init__(self, seed: int, params: dict, ids: dict[str, list[str]], random_fraud: bool = True):
        self.p, self.ids, self.random_fraud = params, ids, random_fraud
        self.rng = np.random.default_rng(np.random.SeedSequence([seed, zlib.crc32(b"transactions")]))
        self.pending: dict[int, list] = {}
        self.truth: dict[str, str] = {}
        self.ghosts = 0

    def pick(self, *kinds: str) -> str:
        pool = [i for k in kinds for i in self.ids[k]]
        return pool[int(self.rng.integers(len(pool)))]

    def distinct(self, n: int) -> list[str]:
        pool = [i for k in ("outpost", "refinery", "depot", "vendor", "broker") for i in self.ids[k]]
        return [str(x) for x in self.rng.choice(pool, size=n, replace=False)]

    def _noisy(self, x: float) -> float:
        return float(x * (1 + self.rng.normal(0, self.p["tx"]["noise"])))

    def tx(self, kind: str, src: str, dst: str, qty: float, price: float) -> dict:
        return {"type": kind, "from_id": src, "to_id": dst, "quantity": qty, "unit_price": self._noisy(price)}

    def honest(self, kind: str) -> tuple[dict, dict]:
        r, p = self.rng, self.p
        if kind == "spice_sale":
            seller, buyer = self.pick("harvester"), self.pick("refinery", "broker")
            q = float(r.uniform(*p["harvest"]["site_quality"]))
            cargo = float(r.uniform(*p["harvest"]["cargo_t"]))
            rec = {"harvester": seller, "cargo_t": cargo, "quality": q,
                   "field_ticks": cargo / (p["harvest"]["yield_t_per_tick"] * q)}
            return self.tx(kind, buyer, seller, self._noisy(cargo), p["prices"][kind]), rec
        if kind == "water_purchase":
            src, dst, qty = self.pick("outpost"), self.pick("vendor"), float(r.uniform(*p["water"]["kl"]))
            rec = {"shipped_kl": self._noisy(qty), "to": src}
        elif kind == "fuel_purchase":
            src, dst, qty = self.pick("harvester"), self.pick("depot"), float(r.uniform(*p["fuel"]["burn"]))
            rec = {"harvester": src, "burned": self._noisy(qty)}
        else:
            src, dst, qty = self.pick("outpost"), self.pick("harvester"), 1.0
            rec = {"harvester": dst}
        return self.tx(kind, src, dst, qty, p["prices"][kind]), rec

    def inject(self, pattern: str, tick: int) -> None:
        for delay, tx, rec in fraud.build(self, pattern):
            self.pending.setdefault(tick + delay, []).append((pattern, tx, rec))

    def step(self, tick: int) -> tuple[list[dict], list[dict]]:
        lo, hi = self.p["tx"]["per_tick"]
        items = [(None, *self.honest(TYPES[int(self.rng.integers(len(TYPES)))]))
                 for _ in range(int(self.rng.integers(lo, hi + 1)))]
        if self.random_fraud and self.rng.random() < self.p["fraud"]["burst_prob"]:
            self.inject(fraud.PATTERNS[int(self.rng.integers(len(fraud.PATTERNS)))], tick)
        items += self.pending.pop(tick, [])
        txs, telemetry = [], []
        for n, (label, tx, rec) in enumerate(items):
            full = {"id": f"T{tick}-{n}", "tick": tick, "ref_id": f"R{tick}-{n}", **tx,
                    "quantity": round(tx["quantity"], 3), "unit_price": round(tx["unit_price"], 2)}
            full["amount_solari"] = round(full["quantity"] * full["unit_price"], 2)
            txs.append(full)
            if rec is not None:
                telemetry.append({"ref_id": full["ref_id"], "tick": tick,
                                  **{k: round(v, 3) if isinstance(v, float) else v for k, v in rec.items()}})
            if label:
                self.truth[full["id"]] = label
        return txs, telemetry
