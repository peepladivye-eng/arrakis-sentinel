"""Demo scenario events and record/replay tapes."""
import gzip
import hashlib
import json
from pathlib import Path

import yaml

from .config import ROOT
from .engine import Engine

SCENARIO = ROOT.parent / "world-service" / "config" / "scenario_demo.yaml"
TAPES = ROOT / "artifacts" / "tapes"


def scenario() -> dict:
    s = yaml.safe_load(SCENARIO.read_text())
    return {"seed": s["seed"], "ticks": s["ticks"],
            "events": [e for e in s["events"] if e.get("owner") == "integrity"]}


def record(policy: str) -> tuple[dict, list[dict]]:
    s = scenario()
    eng = Engine(s["seed"], policy, s["events"], random_fraud=False)
    frames = []
    for _ in range(s["ticks"]):
        eng.step()
        frames.append(eng.snapshot())
    canon = "\n".join(json.dumps(f, sort_keys=True, separators=(",", ":")) for f in frames)
    meta = {"service": "integrity", "seed": s["seed"], "policy": policy, "ticks": s["ticks"],
            "tape_hash": hashlib.sha256(canon.encode()).hexdigest()}
    return meta, frames


def write(policy: str, folder: Path = TAPES) -> dict:
    meta, frames = record(policy)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{policy}.json.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
        f.write(json.dumps({"meta": meta, "frames": frames}, separators=(",", ":")).encode())
    return meta
