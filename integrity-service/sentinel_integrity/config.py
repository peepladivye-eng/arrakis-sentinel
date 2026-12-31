"""Parameters and entity list (self-contained in integrity-service/config)."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ENTITIES = ROOT / "config" / "entities.yaml"


def params() -> dict:
    return yaml.safe_load((ROOT / "config" / "params.yaml").read_text())


def entity_ids() -> dict[str, list[str]]:
    raw = yaml.safe_load(ENTITIES.read_text())
    return {kind: [row[0] for row in rows] for kind, rows in raw.items() if isinstance(rows, list)}
