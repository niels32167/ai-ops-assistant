.PHONY: setup ingest demo test lint typecheck

setup:
	uv sync
	uv run python -m opsassistant.knowledge download
	uv run python -m opsassistant.knowledge ingest

ingest:
	uv run python -m opsassistant.knowledge ingest

demo:
	rm -rf .data/runtime
	MODE=act LLM_PROVIDER=mock HF_HUB_OFFLINE=1 uv run python -m opsassistant.cli demo

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck:
	uv run mypy
