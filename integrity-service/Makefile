export PYTHONPATH := $(CURDIR)
check:
	python3 -m ruff check sentinel_integrity tests scripts
	python3 -m pytest -q
dev:
	python3 -m uvicorn sentinel_integrity.api:app --port 8002
eval:
	python3 scripts/evaluate.py
record-tapes:
	python3 scripts/record_tapes.py
schema:
	python3 scripts/export_schema.py
