# Arrakis Sentinel - world service
PY ?= python3
SEED ?= 2027
export PYTHONPATH := $(CURDIR)

.PHONY: install dev check test lint sim calibrate train recalibrate eval-models eval eval-quick record-tapes \
        schema fetch-power presets-check clean

install:
	$(PY) -m pip install -e ".[dev]"

dev:                       ## live API + WebSocket on :8001
	$(PY) -m uvicorn sentinel_world.api.main:app --port 8001 --reload

check: lint test presets-check

lint:
	$(PY) -m ruff check sentinel_world scripts tests

test:
	$(PY) -m pytest

sim:                       ## 7 sim days, all three policies, KPIs + tape hash (twice for determinism)
	$(PY) scripts/sim.py --seed $(SEED)

calibrate:                 ## worm base rate p0 on validation seeds (baseline: 3-5 losses / week)
	$(PY) scripts/calibrate_base_rate.py

train:                     ## risk + water models, calibration, gamma
	$(PY) -m sentinel_world.ml.train

recalibrate:               ## refit calibration / bounds without retraining trees
	$(PY) -m sentinel_world.ml.train --recalibrate

eval-models:               ## model metrics on test worlds -> artifacts/eval/{risk,water,storm}.json
	$(PY) -m sentinel_world.ml.evaluate

eval: eval-models          ## + ablation -> artifacts/eval/ablation.json, docs/EVAL.md
	$(PY) scripts/run_ablation.py
	$(PY) scripts/make_eval_md.py

eval-quick:                ## 3 policies x 3 seeds
	$(PY) scripts/run_ablation.py --quick

record-tapes:              ## demo scenario x 3 policies -> artifacts/tapes
	$(PY) scripts/record_tapes.py

schema:                    ## OpenAPI + JSON Schema for the frontend's type generation
	$(PY) scripts/export_schema.py

fetch-power:               ## one-time NASA POWER download (needs network)
	$(PY) scripts/fetch_power.py

presets-check:
	$(PY) -c "from sentinel_world.config import list_presets, load_preset; [load_preset(n) for n in list_presets()]; print('presets ok:', list_presets())"

clean:
	rm -rf .pytest_cache .ruff_cache **/__pycache__
