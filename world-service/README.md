# Arrakis Sentinel - world service

The world half of Arrakis Sentinel (Dunesday Track 2): a deterministic desert simulation with a calibrated
worm-risk model, storm nowcast, water forecast and allocation, profit-aware harvest planning, rescue dispatch,
thumpers, sensor spoof detection and self-healing. It hands the frontend a schema, a REST + WebSocket API and
recorded tapes. Fraud, ledger, escrow and roles are the integrity service's.

## Run it

```bash
pip install -e ".[dev]"     # Python 3.12+ (the team uses 3.13)
make dev                    # API + WebSocket on http://localhost:8001 (demo scenario, seed 2027)
make check                  # lint + 34 tests + presets
make sim                    # 7 sim days x 3 policies, KPIs, tape hash twice (determinism)
make record-tapes           # demo scenario x 3 policies -> artifacts/tapes/*.json.gz
make schema                 # artifacts/schema/openapi.json for openapi-typescript
```

Full pipeline: `make calibrate && make train && make eval`.
The trained models are committed in `artifacts/models/`, so `make dev` works without retraining.

## Evidence (from docs/EVAL.md, 20 test seeds, 7 sim days each)

| KPI | Baseline (reactive) | Sentinel full | Paired difference |
|---|---|---|---|
| Spice delivered | 572 t | 689 t | +117 t [+89, +143] |
| Harvesters lost | 3.60 | 1.15 | -2.45 [-3.00, -1.95] |
| Water-shortage outpost-hours | 1.1 | 0.0 | -1.1 [-1.8, -0.5] |
| Net profit (solari, assumptions listed) | 382k | 672k | +290k [+225k, +353k] |

Worm-risk model: ROC-AUC 0.868 (seismic heuristic 0.793, perfect-knowledge oracle 0.889), PR-AUC 12.3x base rate.
Water forecast MAE 0.5% of capacity, p10-p90 coverage 0.817 after conformal adjustment. What is not supported
(robust planning under model error, a measurable world-side trust gain) is listed in `docs/EVAL_NOTES.md`.

## What it does

| Feature | Where |
|---|---|
| Seeded world, hidden worm process, 7-day engine, 3 policies | `world/`, `sim/engine.py`, `sim/policies.py` |
| Threat Oracle: HGB + isotonic, risk index, 90% bound, hotspots with drivers | `ml/features.py`, `ml/risk_model.py`, `ml/uncertainty.py` |
| Storm nowcast (advection) | `ml/storm.py` |
| Water Ledger: quantile HGB + CQR, HiGHS LP, shipments | `ml/water_model.py`, `planning/water_lp.py` |
| Harvest Planner: profit objective, Hungarian, A*, adaptive dwell | `planning/harvest.py`, `planning/profit.py`, `planning/astar.py` |
| Rescue dispatch with deadlines | `planning/rescue.py` |
| Thumper placement | `planning/thumper.py` |
| Pareto plan picker | `planning/pareto.py` |
| Sensor trust, spoof detection, kriging, healing, new-site placement | `trust/` |
| Events: storm, worm surge, sensor spoof, water diversion, supply cut | `sim/events.py`, `config/scenario_demo.yaml` |
| Tapes and black-box replay | `sim/tape.py`, `sim/replay.py` |
| Presets: Arrakis and mining (same engine, different config) | `config/presets/` |
| Ablation and model evaluation | `scripts/run_ablation.py`, `ml/evaluate.py` |

API and snapshot fields: `docs/WORLD_API.md`. All parameters: `config/params.yaml`.

## For the team
- Entity IDs and names come from `config/entities.yaml`
- `fraud_burst` and `ledger_tamper` injects answer `not_owned`
- Net profit here excludes fraud loss
- Role checks are not applied on this service.
