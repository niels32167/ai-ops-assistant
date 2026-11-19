.PHONY: setup ingest demo eval test lint typecheck

setup:
	uv sync
	uv run python -m opsassistant.knowledge download
	uv run python -m opsassistant.knowledge ingest

ingest:
	uv run python -m opsassistant.knowledge ingest

demo: # fresh estate and state; the previous audit log is kept under a new name
	rm -f .data/runtime/estate.json .data/runtime/state.json
	if [ -f .data/runtime/audit.jsonl ]; then \
		mv .data/runtime/audit.jsonl .data/runtime/audit-$$(date +%Y%m%dT%H%M%S).jsonl; fi
	MODE=act LLM_PROVIDER=mock HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli demo

eval:
	LLM_PROVIDER=mock HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli eval

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck:
	uv run mypy
