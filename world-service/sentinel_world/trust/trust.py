"""Trust store with fast loss, slow recovery and quarantine hysteresis (PLAN section 4).

T <- T + eta_up (1 - T)(1 - e) - eta_down T e

Evidence e in [0,1] is event-based with no memory. Below `quarantine_below` an
entity is quarantined until it recovers above `release_above`.
In the world service the trust store holds SENSOR trust.
Counterparty trust (refineries, depots, vendors) belongs to the integrity
service; the world service keeps it at T0 unless an external feed sets it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


def trust_update(T: np.ndarray, e: np.ndarray, eta_up: float, eta_down: float) -> np.ndarray:
    return np.clip(T + eta_up * (1.0 - T) * (1.0 - e) - eta_down * T * e, 0.0, 1.0)


@dataclass
class TrustStore:
    ids: list[str]
    t0: float
    eta_up: float
    eta_down: float
    q_below: float
    release_above: float
    frozen: bool = False
    T: np.ndarray = field(init=False)
    quarantined: np.ndarray = field(init=False)
    history: list[list[float]] = field(init=False)

    def __post_init__(self) -> None:
        self.T = np.full(len(self.ids), self.t0, dtype=float)
        self.quarantined = np.zeros(len(self.ids), dtype=bool)
        self.history = [[] for _ in self.ids]

    def update(self, evidence: np.ndarray) -> tuple[list[int], list[int]]:
        """Apply one tick of evidence. Returns (newly quarantined, newly released) indices."""
        if self.frozen:
            for i in range(len(self.ids)):
                self.history[i].append(float(self.T[i]))
            return [], []
        self.T = trust_update(self.T, evidence, self.eta_up, self.eta_down)
        newly_q = np.where(~self.quarantined & (self.T < self.q_below))[0].tolist()
        newly_r = np.where(self.quarantined & (self.T > self.release_above))[0].tolist()
        self.quarantined[newly_q] = True
        self.quarantined[newly_r] = False
        for i in range(len(self.ids)):
            h = self.history[i]
            h.append(float(self.T[i]))
            if len(h) > 96:
                del h[0]
        return newly_q, newly_r

    def weight(self, full: float, zero: float) -> np.ndarray:
        """Sensor weight: 1 if T >= full, 0 if T < zero (or quarantined), linear in between."""
        w = np.clip((self.T - zero) / (full - zero), 0.0, 1.0)
        w[self.quarantined] = 0.0
        return w
