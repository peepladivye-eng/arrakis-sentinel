import pytest
from fastapi.testclient import TestClient

from sentinel_integrity import api, tape
from sentinel_integrity.engine import Engine
from sentinel_integrity.fraud import PATTERNS


@pytest.mark.parametrize("pattern", PATTERNS)
def test_every_pattern_gets_caught(pattern):
    eng = Engine(5, random_fraud=False)
    for _ in range(30):
        eng.step()
    eng.inject("fraud_burst", {"patterns": [pattern]})
    for _ in range(64):
        eng.step()
    assert set(eng.gen.truth) & set(eng.flagged)


def test_tape_is_deterministic_and_shows_the_tamper():
    meta, frames = tape.record("sentinel_full")
    assert meta == tape.record("sentinel_full")[0]
    assert [frames[0]["tick"], frames[-1]["tick"]] == [1, 288]
    assert frames[259]["ledger_head"]["first_bad"] == 255


def test_roles_edit_and_acknowledge(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "LOG", tmp_path / "log.sqlite")
    boss = {"x-role": "planner"}
    with TestClient(api.app) as c:
        assert c.post("/api/control", json={"action": "step"}).status_code == 403
        assert c.post("/api/control", json={"action": "step", "value": 5}, headers=boss).status_code == 200
        assert c.post("/api/control", json={"action": "set_policy", "value": "x"}, headers=boss).status_code == 422
        r = c.post("/api/ledger/edit", json={"block": 2, "tx": 0, "field": "amount_solari", "value": 1}, headers=boss)
        assert r.json()["first_bad"] == 2
        assert c.get("/api/state").json()["ledger_head"]["first_bad"] == 2
        assert c.post("/api/ledger/acknowledge", headers=boss).json()["first_bad"] is None
        assert c.get("/api/state").status_code == 200
        assert c.get("/api/actions", headers={"x-role": "auditor"}).json()


def test_live_matches_tape_and_stops_at_the_end():
    with TestClient(api.app):
        live = api.app.state.s
        live.reset(288)
        live.playing = True
        live.step()
        assert not live.playing
        assert live.engine.snapshot() == tape.record("sentinel_full")[1][-1]


def test_speed_without_value_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "LOG", tmp_path / "log.sqlite")
    with TestClient(api.app) as c:
        assert c.post("/api/control", json={"action": "speed"}, headers={"x-role": "planner"}).status_code == 422
