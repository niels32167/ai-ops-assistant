.PHONY: setup ingest demo eval test lint typecheck

# Settings for a real provider come from .env (see .env.example). Without it, the
# demo and the eval use the offline mock.
-include .env
export ANTHROPIC_API_KEY OPENAI_API_KEY AZURE_OPENAI_API_KEY AZURE_OPENAI_ENDPOINT \
	AZURE_OPENAI_API_VERSION LLM_MODEL LLM_PRICE_INPUT_PER_MTOK LLM_PRICE_OUTPUT_PER_MTOK \
	LLM_TIMEOUT_SECONDS
LLM_PROVIDER ?= mock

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
	MODE=act LLM_PROVIDER=$(LLM_PROVIDER) HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli demo

eval:
	LLM_PROVIDER=$(LLM_PROVIDER) HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli eval

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck:
	uv run mypy
