"""Builds a ready-to-use Assistant from files and environment variables.

The CLI and the demo use this. Runtime state (simulated estate, state store, audit
log) lives in one folder, so separate CLI invocations continue where the last one
stopped. Nothing here deletes it. `make demo` starts from a fresh estate and state
store, and moves the previous audit log aside rather than deleting it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from opsassistant.assistant import Assistant
from opsassistant.audit.log import JsonlAuditLog
from opsassistant.clock import SystemClock
from opsassistant.config import Limits, load_policy
from opsassistant.knowledge.embeddings import FastEmbedder, data_dir
from opsassistant.knowledge.index import KnowledgeIndex
from opsassistant.knowledge.retriever import Retriever
from opsassistant.llm.interface import LLMAdapter
from opsassistant.llm.mock import FixtureLLM, Fixtures
from opsassistant.models import Ticket
from opsassistant.state.store import StateStore
from opsassistant.tools.simulated_env import SimulatedEstate

POLICY_FILE = Path("config/policy.yaml")
SAMPLE_TICKETS = Path("data/tickets/demo.yaml")


@dataclass(frozen=True)
class SampleTicket:
    ticket: Ticket
    shows: str
    mock: dict[str, list[Any]]


def load_samples(path: Path = SAMPLE_TICKETS) -> list[SampleTicket]:
    return [
        SampleTicket(
            ticket=Ticket.model_validate(item["ticket"]),
            shows=item.get("shows", ""),
            mock=item.get("mock", {}),
        )
        for item in yaml.safe_load(path.read_text(encoding="utf-8"))
    ]


def runtime_dir(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("OPSASSISTANT_RUNTIME_DIR", str(data_dir(environ) / "runtime")))


def make_llm(environ: Mapping[str, str], fixtures: Fixtures) -> LLMAdapter:
    provider = environ.get("LLM_PROVIDER", "mock")
    if provider == "mock":
        return FixtureLLM(fixtures)
    if provider == "anthropic":
        # Imported here, so the mock never needs the provider SDK.
        from opsassistant.llm.anthropic_adapter import AnthropicAdapter

        return AnthropicAdapter.from_env(environ)
    if provider in ("openai", "azure_openai"):
        from opsassistant.llm.openai_adapter import OpenAIAdapter

        try:
            return OpenAIAdapter.from_env(provider, environ)
        except ValueError as error:
            raise SystemExit(f"LLM_PROVIDER={provider}: {error}") from error
    raise SystemExit(
        f"LLM_PROVIDER={provider} is unknown; use mock, anthropic, openai or azure_openai."
    )


def make_judge_llm(environ: Mapping[str, str]) -> LLMAdapter:
    """The groundedness judge for a live eval: JUDGE_MODEL with its own prices, from
    JUDGE_PROVIDER (the answering provider by default)."""
    model = environ.get("JUDGE_MODEL", "").strip()
    if not model:
        raise SystemExit(
            "JUDGE_MODEL is not set: a live eval needs a judge model, ideally not the "
            "answering model (see .env.example)."
        )
    judge_environ = {
        **environ,
        "LLM_PROVIDER": environ.get("JUDGE_PROVIDER") or environ.get("LLM_PROVIDER", "mock"),
        "LLM_MODEL": model,
        "LLM_PRICE_INPUT_PER_MTOK": environ.get("JUDGE_PRICE_INPUT_PER_MTOK", ""),
        "LLM_PRICE_OUTPUT_PER_MTOK": environ.get("JUDGE_PRICE_OUTPUT_PER_MTOK", ""),
    }
    return make_llm(judge_environ, fixtures={})


def load_knowledge(environ: Mapping[str, str] | None = None) -> Retriever:
    embedder = FastEmbedder.from_cache(environ)
    return Retriever(KnowledgeIndex.load(data_dir(environ) / "index"), embedder)


@contextmanager
def open_assistant(environ: Mapping[str, str] | None = None) -> Iterator[Assistant]:
    """An Assistant on the persistent runtime state; the estate is saved on exit."""
    environ = os.environ if environ is None else environ
    folder = runtime_dir(environ)
    estate_file = folder / "estate.json"
    estate = SimulatedEstate.load_or_seed(estate_file)
    fixtures = {sample.ticket.id: sample.mock for sample in load_samples()}
    assistant = Assistant(
        llm=make_llm(environ, fixtures),
        estate=estate,
        policy=load_policy(POLICY_FILE, environ),
        audit_log=JsonlAuditLog(folder / "audit.jsonl"),
        clock=SystemClock(),
        store=StateStore.json_file(folder / "state.json"),
        knowledge=load_knowledge(environ),
        limits=Limits.from_env(environ),
    )
    try:
        yield assistant
    finally:
        estate.save(estate_file)
