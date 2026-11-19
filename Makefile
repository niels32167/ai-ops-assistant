.PHONY: setup ingest demo demo-live eval eval-live compare compare-live test lint typecheck \
	fresh-runtime check-live

# `make demo` and `make eval` always use the offline mock, whatever .env says. Only
# the -live targets call the real provider that LLM_PROVIDER in .env names, and only
# they spend tokens. Settings for a real provider come from .env (see .env.example).
-include .env
export ANTHROPIC_API_KEY OPENAI_API_KEY AZURE_OPENAI_API_KEY AZURE_OPENAI_ENDPOINT \
	AZURE_OPENAI_API_VERSION LLM_MODEL LLM_PRICE_INPUT_PER_MTOK LLM_PRICE_OUTPUT_PER_MTOK \
	LLM_TIMEOUT_SECONDS JUDGE_PROVIDER JUDGE_MODEL JUDGE_PRICE_INPUT_PER_MTOK \
	JUDGE_PRICE_OUTPUT_PER_MTOK
LIVE_PROVIDER := $(LLM_PROVIDER)

setup:
	uv sync
	uv run python -m opsassistant.knowledge download
	uv run python -m opsassistant.knowledge ingest

ingest:
	uv run python -m opsassistant.knowledge ingest

fresh-runtime: # fresh estate and state; the previous audit log is kept under a new name
	rm -f .data/runtime/estate.json .data/runtime/state.json
	if [ -f .data/runtime/audit.jsonl ]; then \
		mv .data/runtime/audit.jsonl .data/runtime/audit-$$(date +%Y%m%dT%H%M%S).jsonl; fi

check-live:
	@if [ -z "$(LIVE_PROVIDER)" ] || [ "$(LIVE_PROVIDER)" = "mock" ]; then \
		echo "No live provider: set LLM_PROVIDER in .env to openai, azure_openai or anthropic."; \
		exit 1; fi
	@echo "Live run with LLM_PROVIDER=$(LIVE_PROVIDER). This spends tokens."

demo: fresh-runtime
	MODE=act LLM_PROVIDER=mock HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli demo

demo-live: check-live fresh-runtime
	MODE=act LLM_PROVIDER=$(LIVE_PROVIDER) HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli demo

eval:
	LLM_PROVIDER=mock HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli eval

eval-live: check-live
	LLM_PROVIDER=$(LIVE_PROVIDER) HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli eval

compare: # side by side, from the summaries the last eval runs wrote; free
	uv run python -m opsassistant.cli compare

compare-live: check-live # mock and live eval, then the comparison; a live miss still compares
	$(MAKE) eval
	-$(MAKE) eval-live
	$(MAKE) compare

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck:
	uv run mypy
