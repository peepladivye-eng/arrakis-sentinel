"""Smoke test for deployed world-service and integrity-service instances.

Usage:
    python scripts/smoke_deploy.py <world_base_url> <integrity_base_url>
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


CHECKPOINTS = [120, 150, 200, 230, 260]


def request(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def check_health(name: str, base_url: str) -> dict:
    status, _, raw = request(f"{base_url}/api/health")
    assert status == 200, f"[{name}] /api/health returned {status}: {raw.decode(errors='replace')}"
    data = json.loads(raw)
    print(f"[PASS] {name} health: {data}")
    return data


def check_cors_preflight(name: str, base_url: str, origin: str) -> None:
    status, hdrs, raw = request(
        f"{base_url}/api/control",
        method="OPTIONS",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-Role",
        },
    )
    assert status in (200, 204), f"[{name}] CORS preflight returned {status}: {raw.decode(errors='replace')}"
    allow_origin = hdrs.get("access-control-allow-origin", "")
    assert allow_origin == origin, f"[{name}] Expected Allow-Origin={origin!r}, got {allow_origin!r}"
    allow_headers = hdrs.get("access-control-allow-headers", "").lower()
    assert "x-role" in allow_headers or "*" in allow_headers, (
        f"[{name}] Expected X-Role in Allow-Headers, got {allow_headers!r}"
    )
    print(f"[PASS] {name} CORS preflight ({origin}, X-Role)")


def post_control(name: str, base_url: str, action: str, value: object = None, headers: dict[str, str] | None = None) -> dict:
    payload: dict[str, object] = {"action": action}
    if value is not None:
        payload["value"] = value
    status, _, raw = request(f"{base_url}/api/control", method="POST", body=payload, headers=headers, timeout=60.0)
    assert status == 200, f"[{name}] /api/control {payload} returned {status}: {raw.decode(errors='replace')}"
    return json.loads(raw)


def get_tick(name: str, base_url: str) -> int:
    status, _, raw = request(f"{base_url}/api/state")
    assert status == 200, f"[{name}] /api/state returned {status}: {raw.decode(errors='replace')}"
    return int(json.loads(raw)["tick"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test deployed Arrakis Sentinel backend services.")
    parser.add_argument("world_url", help="Base URL for world-service")
    parser.add_argument("integrity_url", help="Base URL for integrity-service")
    parser.add_argument("--origin", default="https://arrakis-sentinel.onrender.com", help="Frontend origin for CORS check")
    args = parser.parse_args()

    world_url = args.world_url.rstrip("/")
    integrity_url = args.integrity_url.rstrip("/")
    planner_hdrs = {"X-Role": "planner"}

    check_health("world", world_url)
    check_health("integrity", integrity_url)

    check_cors_preflight("world", world_url, args.origin)
    check_cors_preflight("integrity", integrity_url, args.origin)

    # Reset both to tick 0 under sentinel_full
    post_control("world", world_url, "set_policy", "sentinel_full")
    post_control("world", world_url, "reset")
    post_control("integrity", integrity_url, "set_policy", "sentinel_full", headers=planner_hdrs)
    post_control("integrity", integrity_url, "reset", 0, headers=planner_hdrs)

    current = 0
    for target in CHECKPOINTS:
        delta = target - current
        w_res = post_control("world", world_url, "step", delta)
        i_res = post_control("integrity", integrity_url, "step", delta, headers=planner_hdrs)
        w_tick = int(w_res["tick"])
        i_tick = int(i_res["tick"])
        w_state_tick = get_tick("world", world_url)
        i_state_tick = get_tick("integrity", integrity_url)
        assert w_tick == target and w_state_tick == target, (
            f"[world] Expected tick {target}, got control={w_tick}, state={w_state_tick}"
        )
        assert i_tick == target and i_state_tick == target, (
            f"[integrity] Expected tick {target}, got control={i_tick}, state={i_state_tick}"
        )
        current = target
        print(f"[PASS] Checkpoint tick={target} matched on both services")

    # Verify policy change keeps the current tick
    w_pol = post_control("world", world_url, "set_policy", "sentinel_no_trust")
    i_pol = post_control("integrity", integrity_url, "set_policy", "sentinel_no_trust", headers=planner_hdrs)
    assert int(w_pol["tick"]) == current, f"[world] Policy change altered tick: {w_pol['tick']} != {current}"
    assert int(i_pol["tick"]) == current, f"[integrity] Policy change altered tick: {i_pol['tick']} != {current}"
    assert get_tick("world", world_url) == current
    assert get_tick("integrity", integrity_url) == current
    print(f"[PASS] Policy change kept tick={current} on both services")

    # Restore default state for clean demo readiness
    post_control("world", world_url, "set_policy", "sentinel_full")
    post_control("world", world_url, "reset")
    post_control("integrity", integrity_url, "set_policy", "sentinel_full", headers=planner_hdrs)
    post_control("integrity", integrity_url, "reset", 0, headers=planner_hdrs)
    print("[PASS] All smoke checks passed and services restored to tick 0 (sentinel_full)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
