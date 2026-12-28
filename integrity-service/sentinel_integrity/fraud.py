"""Nine injected fraud patterns. Each returns (delay_ticks, tx, telemetry_record | None).

Labels are kept by the generator for evaluation only; detectors never see them.
"""
PATTERNS = ("phantom_harvest", "water_diversion", "structuring", "wash_trading", "price_manipulation",
            "ghost_vendor", "under_declared", "fuel_theft", "collusion_ring")


def build(g, pattern: str) -> list[tuple]:
    r = g.rng
    if pattern in ("phantom_harvest", "under_declared", "price_manipulation"):
        tx, rec = g.honest("spice_sale")
        if pattern == "price_manipulation":
            tx["unit_price"] *= 1 + float(r.choice([-1, 1]) * r.uniform(0.4, 0.8))
        else:
            lo, hi = (1.3, 3.0) if pattern == "phantom_harvest" else (0.3, 0.7)
            tx["quantity"] *= float(r.uniform(lo, hi))
        return [(0, tx, rec)]
    if pattern in ("water_diversion", "fuel_theft"):
        tx, rec = g.honest("water_purchase" if pattern == "water_diversion" else "fuel_purchase")
        tx["quantity"] *= float(r.uniform(1.5, 2.5))
        return [(0, tx, rec)]
    price = g.p["prices"]["spice_sale"]
    if pattern == "structuring":
        seller, buyer = g.pick("harvester"), g.pick("refinery", "broker")
        out = []
        for k in range(4):
            qty = float(r.uniform(0.90, 0.99)) * g.p["fraud"]["report_threshold"] / price
            rec = {"harvester": seller, "cargo_t": qty}
            out.append((k * 3, g.tx("spice_sale", buyer, seller, qty, price), rec))
        return out
    if pattern == "wash_trading":
        ring = g.distinct(int(r.integers(2, 5)))
        qty = float(r.uniform(2, 8))
        return [(k, g.tx("spice_sale", a, ring[(k + 1) % len(ring)], qty * float(r.uniform(0.995, 1.005)), price), None)
                for k, a in enumerate(ring)]
    if pattern == "ghost_vendor":
        g.ghosts += 1
        ghost, payer = f"GHO-{g.ghosts:02d}", g.pick("outpost")
        water = g.p["prices"]["water_purchase"]
        return [(k * 2, g.tx("water_purchase", payer, ghost, float(r.uniform(4, 12)), water), None) for k in range(5)]
    ring = g.distinct(5)  # collusion_ring: two-way, uneven amounts, balanced over 48 ticks
    out = []
    for k, a in enumerate(ring):
        b, qty = ring[(k + 1) % 5], float(r.uniform(1, 9))
        out.append((k * 4, g.tx("spice_sale", a, b, qty, price), None))
        out.append((24 + k * 4, g.tx("spice_sale", b, a, qty, price), None))
    return out
