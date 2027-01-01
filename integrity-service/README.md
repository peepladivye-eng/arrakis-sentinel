## Integrity service 

Fraud detection, trust scores, a tamper-evident ledger, escrow and roles. All data is synthetic.

### `sentinel_integrity/`
| File | Purpose |
|---|---|
| `__init__.py` | Marks the Python package |
| `config.py` | Loads settings and shared entity IDs |
| `generator.py` | Generates transactions and physical records |
| `fraud.py` | Injects nine fraud patterns |
| `detectors.py` | Scores transactions and gives reasons |
| `trust.py` | Updates trust and quarantine |
| `ledger.py` | Hash-chained ledger with tamper detection |
| `engine.py` | Runs each tick, including escrow |
| `schemas.py` | Data contract for the frontend |
| `api.py` | REST and WebSocket server, roles, action log |
| `tape.py` | Records the demo scenario |

### Scripts and tests
| File | Purpose |
|---|---|
| `scripts/evaluate.py` | Measures detection and fraud loss |
| `scripts/record_tapes.py` | Records tapes for three policies |
| `scripts/export_schema.py` | Exports `openapi.json` |
| `tests/test_foundation.py` | Tests data, trust and ledger |
| `tests/test_service.py` | Tests detection, tapes, live mode and roles |

### Other
| Path | Purpose |
|---|---|
| `config/params.yaml` | Prices, thresholds and weights |
| `artifacts/` | Generated results, tapes and schema |
| `docs/EVAL.md` | Evaluation results and limits |
| `README.md` | Setup and frontend notes |
| `Makefile` | Command shortcuts |
| `pyproject.toml` | Dependencies and tool settings |
| `.gitignore` | Keeps the action log out of Git |
| `../.github/workflows/integrity.yml` | Runs lint and tests on GitHub |

### Run (Python 3.12+, the team uses 3.13)
    pip install -e ".[dev]"
    python -m pytest
    python -m uvicorn sentinel_integrity.api:app --port 8002
