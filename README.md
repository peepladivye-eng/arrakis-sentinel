# Arrakis Sentinel — Backend Services

Trust-aware command centre backend for Arrakis Sentinel, consisting of two standalone FastAPI services:

- **`world-service`** (`:8001`): 64x64 grid simulation, ML risk & water models (`scikit-learn`), LP/A* planning (`scipy`), and WebSocket snapshot stream.
- **`integrity-service`** (`:8002`): Supply-chain ledger, fraud detection, trust scoring, and action audit log.

Both services run a single in-memory `Session` (`scenario_demo`, seed `2027`, `288` ticks, policy `sentinel_full`), so each must run with **1 worker / 1 instance**.

## Requirements

- **Python 3.12+** (required by `numpy==2.5.3`)

## Local Development & Tests

### world-service
```bash
cd world-service
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest
ruff check sentinel_world scripts tests
uvicorn sentinel_world.api.main:app --port 8001 --workers 1
```

### integrity-service
```bash
cd integrity-service
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest
ruff check sentinel_integrity tests scripts
uvicorn sentinel_integrity.api:app --port 8002 --workers 1
```

## Environment Variables

| Variable | Description | Default |
|---|---|---|
| `CORS_ORIGINS` | Comma-separated allowed frontend origins (merged with localhost defaults `http://localhost:5173`, `http://127.0.0.1:5173`) | `""` (localhost defaults only) |

Both services allow `X-Role` and all standard CORS headers/methods.

## Deployment

### Render (Primary — Free 512 MB)
1. Push this repository to GitHub.
2. In Render Dashboard, choose **New + -> Blueprint** and connect `peepladivye-eng/arrakis-sentinel`.
3. Render reads [`render.yaml`](render.yaml) and provisions `arrakis-sentinel-world` and `arrakis-sentinel-integrity` with `PYTHON_VERSION=3.12.10`, `--workers 1`, and `CORS_ORIGINS=https://arrakis-sentinel.onrender.com`.

### Modal (Fallback — Always Warm, Max 1 Container)
```bash
pip install modal
modal deploy modal_app.py
```

## Smoke Verification

```bash
python scripts/smoke_deploy.py <world_base_url> <integrity_base_url>
```

## Live URLs

- **world-service**: https://arrakis-sentinel-world.onrender.com (`/api/health`)
- **integrity-service**: https://arrakis-sentinel-integrity.onrender.com (`/api/health`)
- **Frontend**: https://arrakis-sentinel.onrender.com
