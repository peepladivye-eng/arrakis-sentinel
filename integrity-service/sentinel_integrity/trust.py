"""Trust per entity: fast loss, slow recovery, quarantine with hysteresis."""


class TrustStore:
    def __init__(self, ids: list[str], p: dict):
        self.p = p
        self.trust = {i: p["t0"] for i in ids}
        self.quarantined: set[str] = set()

    def update(self, evidence: dict[str, float]) -> None:
        """Call once per tick. Evidence is in [0, 1]; missing entities have none."""
        p = self.p
        for i in evidence:
            self.trust.setdefault(i, p["t0"])
        for i, t in self.trust.items():
            e = min(1.0, max(0.0, evidence.get(i, 0.0)))
            t += p["eta_up"] * (1 - t) * (1 - e) - p["eta_down"] * t * e
            self.trust[i] = t
            if t < p["quarantine_below"]:
                self.quarantined.add(i)
            elif t > p["release_above"]:
                self.quarantined.discard(i)
