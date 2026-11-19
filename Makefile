.PHONY: setup test lint typecheck

setup:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck:
	uv run mypy
