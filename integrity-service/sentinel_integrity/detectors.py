"""Fraud detectors combined by noisy-or. Later evidence can raise the score of an earlier transaction."""
import math

import networkx as nx
import numpy as np


def logistic(x: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


class Detectors:
    def __init__(self, params: dict):
        self.p = params["fraud"]
        self.yield_t = params["harvest"]["yield_t_per_tick"]
        self.txs: dict[str, dict] = {}
        self.parts: dict[str, dict[str, float]] = {}
        self.window: list[dict] = []
        self.prices: dict[str, list[float]] = {}
        self.has_physical: set[str] = set()
        self.first_seen: dict[str, int] = {}
        self.backed: set[str] = set()  # ids of payments that have a physical record

    def _add(self, tx_id: str, name: str, s: float) -> None:
        d = self.parts[tx_id]
        d[name] = max(d.get(name, 0.0), s)

    def score(self, tx_id: str) -> float:
        miss = 1.0
        for k, s in self.parts[tx_id].items():
            miss *= 1 - self.p["weights"][k] * s
        return 1 - miss

    def reasons(self, tx_id: str) -> list[str]:
        w = {k: self.p["weights"][k] * s for k, s in self.parts[tx_id].items()}
        return sorted((k for k in w if w[k] >= 0.3), key=lambda k: -w[k])

    def process(self, tick: int, txs: list[dict], telemetry: list[dict]) -> list[str]:
        """Score this tick; returns ids of every transaction whose score rose."""
        records = {r["ref_id"]: r for r in telemetry}
        before = {t["id"]: self.score(t["id"]) for t in self.window}
        for t in txs:
            self.txs[t["id"]], self.parts[t["id"]] = t, {}
            self.first_seen.setdefault(t["from_id"], tick)
            self.first_seen.setdefault(t["to_id"], tick)
            rec = records.get(t["ref_id"])
            if rec:
                self.backed.add(t["id"])
                self.has_physical |= {t["from_id"], t["to_id"]}
                self._reconcile(t, rec)
            self._price(t)
        self.window = [t for t in self.window if tick - t["tick"] < 96] + txs
        recent = [t for t in self.window if tick - t["tick"] < 24]
        self._structuring(txs, recent)
        self._cycles(txs, recent)
        self._ghost(tick, txs, recent)
        if tick % 8 == 0:
            self._rings()
        return [t["id"] for t in self.window if self.score(t["id"]) > before.get(t["id"], 0.0)]

    def _reconcile(self, t: dict, rec: dict) -> None:
        for key, name, tol in (("cargo_t", "quantity_mismatch", 0.2), ("shipped_kl", "water_balance", 0.25),
                               ("burned", "fuel_mismatch", 0.3)):
            if key in rec:
                r = (t["quantity"] - rec[key]) / max(rec[key], 1e-6)
                if key == "cargo_t" and r < 0:
                    name, tol = "mass_balance", 0.2
                    if "field_ticks" in rec:  # GPS time in the field says what should have been dug
                        dug = self.yield_t * rec["quality"] * rec["field_ticks"]
                        r = (t["quantity"] - dug) / max(dug, 1e-6)
                self._add(t["id"], name, logistic((abs(r) - tol) * 40))

    def _price(self, t: dict) -> None:
        hist = self.prices.setdefault(t["type"], [])
        if len(hist) >= 5:
            med = float(np.median(hist[-200:]))
            self._add(t["id"], "price", logistic((abs(t["unit_price"] - med) / med - 0.3) * 60))
        hist.append(t["unit_price"])

    def _structuring(self, txs: list[dict], recent: list[dict]) -> None:
        top = self.p["report_threshold"]

        def near(t):
            return 0.88 * top <= t["amount_solari"] < top

        for seller in {t["to_id"] for t in txs if near(t)}:
            hits = [t for t in recent if t["to_id"] == seller and near(t)]
            if len(hits) >= 3:
                for t in hits:
                    self._add(t["id"], "structuring", 0.95)

    def _cycles(self, txs: list[dict], recent: list[dict]) -> None:
        out: dict[str, list[dict]] = {}
        for t in recent:
            out.setdefault(t["from_id"], []).append(t)

        def walk(node, start, amount, path):
            for e in out.get(node, []):
                if abs(e["amount_solari"] - amount) > 0.08 * amount or e in path:
                    continue
                if e["to_id"] == start:
                    for member in path + [e]:
                        self._add(member["id"], "wash_cycle", 0.95)
                elif len(path) < 3:
                    walk(e["to_id"], start, amount, path + [e])

        for t in txs:
            walk(t["to_id"], t["from_id"], t["amount_solari"], [t])

    def _ghost(self, tick: int, txs: list[dict], recent: list[dict]) -> None:
        for payee in {t["to_id"] for t in txs}:
            if payee in self.has_physical or tick - self.first_seen[payee] > 48:
                continue
            hits = [t for t in recent if t["to_id"] == payee]
            if len(hits) >= 3:
                for t in hits:
                    self._add(t["id"], "ghost_vendor", 0.95)

    def _rings(self) -> None:
        """Communities among two-way payment pairs. Honest trade is one-way, so it is left out."""
        flows: dict[tuple[str, str], float] = {}
        unbacked = [t for t in self.window if t["id"] not in self.backed]
        for t in unbacked:
            k = (t["from_id"], t["to_id"])
            flows[k] = flows.get(k, 0.0) + t["amount_solari"]
        u = nx.Graph()
        for (a, b), w in flows.items():
            if (b, a) in flows:
                u.add_edge(a, b, weight=w + flows[(b, a)])
        for c in nx.community.louvain_communities(u, seed=0) if u else []:
            if not 3 <= len(c) <= 8:
                continue
            pairs = {k: w for k, w in flows.items() if k[0] in c and k[1] in c and (k[1], k[0]) in flows}
            balanced = 0
            for n in c:
                out = sum(w for (a, _), w in pairs.items() if a == n)
                into = sum(w for (_, b), w in pairs.items() if b == n)
                balanced += abs(into - out) <= 0.1 * (into + out)
            if balanced > len(c) / 2:
                for t in unbacked:
                    if (t["from_id"], t["to_id"]) in pairs:
                        self._add(t["id"], "ring", 0.95)
