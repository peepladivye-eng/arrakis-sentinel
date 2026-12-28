import numpy as np

from sentinel_integrity.config import entity_ids, params
from sentinel_integrity.generator import Generator
from sentinel_integrity.ledger import Ledger
from sentinel_integrity.trust import TrustStore


def run(seed=7, ticks=20):
    g = Generator(seed, params(), entity_ids(), random_fraud=False)
    return [g.step(t) for t in range(ticks)]


def test_same_seed_same_data_and_every_tx_backed():
    assert run() == run()
    assert run() != run(seed=8)
    for txs, tel in run():
        assert 3 <= len(txs) <= 8
        assert [t["ref_id"] for t in txs] == [r["ref_id"] for r in tel]


def test_false_flags_do_not_ruin_an_honest_entity():
    s, rng, seen = TrustStore(["A"], params()["trust"]), np.random.default_rng(1), []
    for _ in range(672):
        s.update({"A": 0.6} if rng.random() < 0.03 else {})
        seen.append(s.trust["A"])
    assert np.mean(seen) >= 0.7


def test_quarantine_is_fast_and_release_is_slow():
    s = TrustStore(["A"], params()["trust"])
    for _ in range(4):
        s.update({"A": 1.0})
    assert s.trust["A"] < 0.35 and "A" in s.quarantined
    while s.trust["A"] <= 0.5:
        s.update({})
    assert "A" in s.quarantined


def test_tamper_is_located_attributed_and_restorable():
    led = Ledger()
    for t, (txs, tel) in enumerate(run()):
        led.append(t, txs, tel)
    assert led.verify() is None
    owner = led.blocks[5]["txs"][0]["from_id"]
    led.tamper(5, 0, "amount_solari", 1.0)
    assert led.verify() == 5
    assert led.altered_owners(5) == {owner}
    led.restore(5)
    assert led.verify() is None
