# Arrakis Sentinel

**A trust-aware command centre for a desert spice-mining operation.** Dunesday Hackathon (IGDTUW), Track 2.

Arrakis Sentinel forecasts sandworm attacks, storms and water shortages, plans harvester routes and rescues around
them, and checks its own inputs: spoofed sensors are quarantined and rebuilt from their neighbours, and fraudulent
payments and ledger tampering are flagged before they cost money. Planners, field crews and auditors each get their
own view of the same live simulation.

> All data is synthetic, seeded and generated in this repository. Every number below comes from simulation.

**Live demo:** https://arrakis-sentinel.onrender.com
(The free Render tier sleeps. If the services take longer than 15 s to wake up, the app plays the recorded demo run
and shows `REPLAY · OFFLINE`. Click that badge to retry live mode.)

---

## What it does

| Problem on Arrakis | What Sentinel does |
|---|---|
| Sandworms destroy harvesters | Calibrated worm-risk map (P(attack within 2 h) plus a 90% upper bound), risk-aware A* routing, thumper placement, and automatic rescue dispatch when a crawler cannot leave a threat zone in time |
| Storms | Storm nowcast drives re-planning before the front arrives |
| Outposts run dry | Water forecast with p10-p90 bands (conformal-calibrated) and LP water allocation over caravans |
| Sensors can lie | Each pylon is checked against its neighbours. A spoofed reading is quarantined and the risk map is rebuilt without it |
| Fraud and ledger tampering | Nine fraud patterns detected with reason codes, trust scores, escrow holds, and a hash-chained ledger that pinpoints the first altered block |

Three policies run on the same seeded world so the effect of each layer can be measured:
**Baseline** (no forecasts), **Sentinel** (forecasts and optimisers) and **Sentinel + Trust** (adds sensor and
payment screening).

## Measured impact

Test seeds 71-90 (never used for training), 7 sim days each, same events for every policy. Means with 95% bootstrap
intervals. The source files are `world-service/docs/EVAL.md` and `integrity-service/docs/EVAL.md`.

| KPI (per 7 days) | Baseline | Sentinel | Sentinel + Trust |
|---|---|---|---|
| Spice delivered (t) | 571.8 | 687.8 | **688.8** |
| Harvesters lost | 3.60 | 1.40 | **1.15** |
| Water-shortage outpost-hours | 1.1 | 0.0 | **0.0** |
| Net profit before fraud (solari) | 381,931 | 651,468 | **672,001** |
| Fraud loss (solari) | 382,235 | 382,235 | **309,408** |

Sentinel + Trust vs Baseline: **-2.45 harvesters lost** [-3.00, -1.95], **+290k solari profit** [225k, 353k],
**-72.8k solari fraud loss** [-82.1k, -63.3k].

| Model | Result |
|---|---|
| Worm risk | ROC-AUC 0.868 (seismic heuristic 0.793, oracle ceiling 0.889), PR-AUC 12.3x base rate, calibration error 0.118 x base rate |
| Water forecast (+6 h) | p50 MAE 0.5% of capacity (persistence 2.35%), p10-p90 coverage 0.817 after CQR |
| Storm nowcast | Beats persistence at +1 h, +2 h and +3 h |
| Fraud detection | ROC-AUC 0.95, false-positive rate 0.02%, recall 0.87-1.00 across the nine patterns |

**Known limits** (also in the EVAL docs):
- Top-5% hotspot recall is 0.39, below the 0.50 target; the oracle ceiling is only 0.435.
- We wrote both the fraud generator and the detectors, so the detection scores flatter the detectors.

## Architecture

```mermaid
flowchart LR
  subgraph FE["frontend (React 19 + Three.js, :5173)"]
    UI["Planner / Field Crew / Auditor views"]
  end
  subgraph W["world-service (FastAPI, :8001)"]
    SIM["Seeded simulation"] --> ML["Risk, water, storm models (scikit-learn)"]
    ML --> PLAN["A* routing, LP water, rescue, thumpers"]
    SIM --> TRUST["Sensor checks and self-healing"]
  end
  subgraph I["integrity-service (FastAPI, :8002)"]
    GEN["Transactions"] --> DET["Fraud detectors"] --> TS["Trust and escrow"]
    GEN --> LED["Hash-chained ledger"]
  end
  W -- "WebSocket /ws snapshots" --> FE
  I -- "WebSocket /ws snapshots" --> FE
  FE -- "controls and injects (WS)" --> W
  FE -- "controls, injects, ledger edits (REST, X-Role)" --> I
```

- The **world service** owns the map, harvesters, outposts, sensors, models and planners.
- The **integrity service** owns payments, fraud, trust, escrow, the ledger and the action log. Both services run
  the same demo scenario (seed 2027, 288 ticks = 3 sim days) in step with each other.
- The **frontend** merges both streams into one frame per tick. It holds no business logic: every number on screen
  comes from a service or from a recorded tape.
- **Replay mode:** recorded tapes of all three policies ship in `frontend/public/tapes/`, so the UI works with no
  backend at all (`?source=replay`).

## Repository layout

| Path | What it is |
|---|---|
| `world-service/` | Simulation, ML models (committed in `artifacts/models/`), planners, sensor trust, REST + WS API, tapes, evaluation |
| `integrity-service/` | Transaction generator, fraud patterns and detectors, trust, ledger, escrow, roles, REST + WS API |
| `frontend/` | Vite + React 19 + React Three Fiber client. See `frontend/AGENTS.md` for the code rules and `frontend/docs/CONTRACT.md` for the data contract |
| `render.yaml` | Render blueprint: static frontend + both services |
| `modal_app.py` | Fallback deployment of both services on Modal |
| `scripts/smoke_deploy.py` | Smoke test against deployed services |
| `.github/workflows/` | CI for each part (lint, tests, build) |

## Run it locally

**Requirements:** Python 3.13 (3.12 also works) and Node.js 22.18+ (CI uses Node 24).

Open three terminals at the repo root.

**1. World service** (http://localhost:8001)
```bash
cd world-service
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn sentinel_world.api.main:app --port 8001
```

**2. Integrity service** (http://localhost:8002)
```bash
cd integrity-service
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn sentinel_integrity.api:app --port 8002
```

**3. Frontend** (http://localhost:5173)
```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. The app connects to both services; the top bar shows `SOURCE LIVE`.

| URL | Mode |
|---|---|
| `http://localhost:5173/` | Live (falls back to replay if the world service is down) |
| `http://localhost:5173/?source=replay` | Recorded demo tapes, no backend needed |

Both services keep one in-memory session, so run each with a single worker.

## Demo walkthrough (about 90 seconds at 1x)

1. **Planner view.** Press play. The threat panel ranks hotspots by P(attack within 2 h); routes bend around them.
2. **Tick 120, storm front.** The nowcast moves in from the north-east and harvesters re-plan.
3. **Tick 150, worm surge** near spice field F10. Risk rises and rescues are dispatched if a crawler cannot get out
   in time.
4. **Tick 200, sensor spoof.** Pylon SEN-10 reports calm next to the surge. Sentinel + Trust quarantines it on the
   same tick and rebuilds the risk map. Baseline trusts it and loses crawlers.
5. **Tick 230, fraud burst.** Phantom harvests and wash trades appear as flagged transactions with reason codes and
   escrow holds.
6. **Tick 260, ledger tamper.** The integrity panel shows the chain break at block 255.
7. **Auditor view.** In **Ledger Audit**, pick a block, change an amount, press **Tamper**, then **Verify chain**:
   the server finds the first broken block. **Restore from seal** repairs it.
8. **Impact (`I`).** Measured results across 20 test seeds, with this run's numbers alongside.

Switch policies in the top bar to replay the same world under Baseline, Sentinel or Sentinel + Trust. In live mode
you can also inject events yourself:

| Key | Event |
|---|---|
| Shift+S | Storm |
| Shift+W | Worm surge |
| Shift+F | Fraud burst |
| Shift+X | Sensor spoof |
| Shift+T | Ledger tamper |

## Tests and checks

```bash
cd world-service && make check        # ruff + 34 tests + preset check
cd integrity-service && make check    # ruff + 17 tests
cd frontend && npm run check          # tsc + eslint + 284 vitest tests
cd frontend && npm run build && npm run budgets   # bundle, tape and draw-call budgets
```

**Reproducing the results.** Run `make calibrate && make train && make eval` in `world-service` and `make eval` in
`integrity-service`. Then run `npm run impact` in `frontend` to rebuild the Impact panel data. Retraining changes the
models, so the recorded demo tapes would need re-recording (`make record-tapes`, then `npm run tapes:backend`).

## Configuration

| Variable | Where | Purpose |
|---|---|---|
| `CORS_ORIGINS` | both services | Extra allowed frontend origins, comma-separated (localhost:5173 is always allowed) |
| `VITE_WORLD_URL`, `VITE_INTEGRITY_URL` | frontend build | Service base URLs (default `http://localhost:8001` / `:8002`) |
| `VITE_SOURCE` | frontend build | `live` (default), `replay` or `mock` |

## Deployment

- **Render (primary).** New -> Blueprint -> this repository. `render.yaml` creates the static frontend and both
  services (Python 3.13, one worker each).
- **Modal (fallback, always warm).** Run `pip install modal && modal deploy modal_app.py`.
- **Smoke test.** Run `python scripts/smoke_deploy.py <world_url> <integrity_url>`; it checks health, CORS and that
  both services agree at every scenario beat. Add `--origin http://localhost:5173` when testing local services.

## Team

| Part | Owner |
|---|---|
| World service (simulation, risk, water and storm models, planning, rescue, sensor trust) and frontend | Mehul Gupta |
| Integrity service (fraud, trust, ledger, escrow, roles) | Garv Chawla |
| Frontend and deployment | Divye |
| Design | Aryan Bhasin |
