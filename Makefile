.PHONY: dev test test-unit test-integration eval eval-gate lint fmt ingest typecheck

dev:            ## docker compose up (ingest corpus with make ingest)
	docker compose -f infra/docker/compose.yml up --build

test:           ## unit + integration
	uv run pytest tests/unit tests/integration

test-unit:
	uv run pytest tests/unit

test-integration:
	uv run pytest tests/integration -m integration

eval:           ## run golden set, write results to eval-results/
	uv run python -m tests.evals.run --golden tests/evals/golden.jsonl

eval-gate:      ## fail if faithfulness regresses > 5% vs baseline
	uv run python -m tests.evals.run --golden tests/evals/golden.jsonl --gate tests/evals/baseline.json --max-drop 0.05

lint:
	uv run ruff check . && uv run ruff format --check . && uv run mypy

typecheck:
	uv run mypy

fmt:
	uv run ruff format . && uv run ruff check --fix .

ingest:         ## ingest data/corpus/*.pdf via the worker queue
	uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus --wait
