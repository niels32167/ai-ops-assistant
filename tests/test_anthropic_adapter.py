"""Issue 14: contract tests for the Anthropic adapter.

The real SDK talks to a mock HTTP transport that answers with responses in the
Messages API format (tests/fixtures/anthropic/). No test makes a live call. The tests
go through the workflow's own triage and Resolution step functions, so they check the
mapping all the way to our validated schemas.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
from scenario import make_ticket, triage_output

from opsassistant.app import make_llm
from opsassistant.llm.anthropic_adapter import AnthropicAdapter
from opsassistant.llm.interface import (
    InvalidModelOutputError,
    LLMUnavailableError,
    ModelRefusalError,
    ProviderRequestError,
)
from opsassistant.models import Category, TriageResult
from opsassistant.tools.registry import default_registry
from opsassistant.workflow.resolution import (
    ActionDecision,
    HandBack,
    ResolutionState,
    resolve,
)
from opsassistant.workflow.triage import PROMPT as TRIAGE_PROMPT
from opsassistant.workflow.triage import triage

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic"
SRC = Path(__file__).parent.parent / "src" / "opsassistant"


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeApi:
    """Answers each request with the next scripted response and keeps what was sent."""

    def __init__(self, *responses: tuple[int, str] | Exception) -> None:
        self._responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        status, fixture = response
        return httpx2.Response(status, json=recorded(fixture))

    def body(self, index: int = -1) -> Any:
        return json.loads(self.requests[index].content)


def adapter(api: FakeApi, model: str = "claude-opus-5-5") -> AnthropicAdapter:
    client = anthropic.Anthropic(
        api_key="test-key",
        http_client=httpx2.Client(transport=httpx2.MockTransport(api.handle)),
        max_retries=0,
    )
    return AnthropicAdapter(client, model=model)


def no_sleep() -> tuple[list[float], Callable[[float], None]]:
    slept: list[float] = []
    return slept, slept.append


def resolution_state() -> ResolutionState:
    return ResolutionState(
        ticket=make_ticket(), triage=TriageResult.model_validate(triage_output())
    )


# Structured triage


def test_a_structured_triage_result() -> None:
    api = FakeApi((200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api), make_ticket(), sleep)

    assert result.value.category is Category.infrastructure
    assert result.value.suggested_runbook_ids == ["RB-002"]
    body = api.body()
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == TRIAGE_PROMPT.text
    assert [m["role"] for m in body["messages"]] == ["user"]
    assert "<ticket>" in body["messages"][0]["content"]
    output_format = body["output_config"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["schema"]["properties"]["category"] == {"$ref": "#/$defs/Category"}
    assert "tools" not in body


# The Resolution step


def test_a_tool_call_becomes_a_proposed_action() -> None:
    api = FakeApi((200, "tool_use.json"))
    _, sleep = no_sleep()
    specs = default_registry().specs()

    result = resolve(adapter(api), resolution_state(), specs, sleep)

    decision = result.value.root
    assert isinstance(decision, ActionDecision)
    action = decision.to_proposed_action()
    assert action.tool == "check_disk_usage"
    assert action.args == {"host": "app-test-01"}
    assert action.reason == "RB-002 starts by checking usage."
    assert action.source_chunk_ids == ["RB-002#checks"]

    body = api.body()
    assert [t["name"] for t in body["tools"]] == [s.name for s in specs]
    disk = next(t for t in body["tools"] if t["name"] == "check_disk_usage")
    assert set(disk["input_schema"]["properties"]) == {"host", "reason", "source_chunk_ids"}
    assert "reason" in disk["input_schema"]["required"]
    assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert "output_config" not in body


def test_a_hand_back_comes_back_as_json_text() -> None:
    api = FakeApi((200, "hand_back.json"))
    _, sleep = no_sleep()

    result = resolve(adapter(api), resolution_state(), default_registry().specs(), sleep)

    decision = result.value.root
    assert isinstance(decision, HandBack)
    assert decision.cited_chunk_ids == ["RB-002#checks"]


def test_earlier_turns_are_sent_as_alternating_messages() -> None:
    api = FakeApi((200, "triage_invalid.json"), (200, "triage.json"))
    _, sleep = no_sleep()

    triage(adapter(api), make_ticket(), sleep)

    retry = api.body()
    assert [m["role"] for m in retry["messages"]] == ["user", "assistant", "user"]
    assert "did not match the schema" in retry["messages"][2]["content"]


# Failures


def test_invalid_output_surfaces_as_a_validation_failure() -> None:
    api = FakeApi((200, "triage_invalid.json"), (200, "triage_invalid.json"))
    _, sleep = no_sleep()

    with pytest.raises(InvalidModelOutputError) as raised:
        triage(adapter(api), make_ticket(), sleep)

    assert len(api.requests) == 2  # one retry with the validation error
    assert raised.value.usage.input_tokens == 2200


def test_a_timeout_is_retried_with_backoff_then_unavailable() -> None:
    timeout = httpx2.ReadTimeout("timed out")
    api = FakeApi(timeout, timeout, timeout)
    slept, sleep = no_sleep()

    with pytest.raises(LLMUnavailableError):
        triage(adapter(api), make_ticket(), sleep)

    assert len(api.requests) == 3
    assert slept == [1.0, 2.0]


@pytest.mark.parametrize("status", [429, 500, 529])
def test_overload_rate_limits_and_server_errors_are_retried(status: int) -> None:
    api = FakeApi((status, "error_overloaded.json"), (200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api), make_ticket(), sleep)

    assert result.value.category is Category.infrastructure
    assert len(api.requests) == 2


def test_a_rejected_request_is_not_retried() -> None:
    api = FakeApi((401, "error_authentication.json"))
    _, sleep = no_sleep()

    with pytest.raises(ProviderRequestError) as raised:
        triage(adapter(api), make_ticket(), sleep)

    assert len(api.requests) == 1
    assert "401" in raised.value.describe()


def test_a_refusal_is_not_retried_and_keeps_its_usage() -> None:
    api = FakeApi((200, "refusal.json"))
    _, sleep = no_sleep()

    with pytest.raises(ModelRefusalError) as raised:
        triage(adapter(api), make_ticket(), sleep)

    assert len(api.requests) == 1
    assert raised.value.usage.input_tokens == 900
    assert "cyber" in raised.value.describe()


# Usage, cost and configuration


def test_usage_and_cost_come_from_the_response() -> None:
    api = FakeApi((200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api), make_ticket(), sleep)

    assert result.usage.input_tokens == 1200
    assert result.usage.output_tokens == 300
    # claude-opus-5-5: $4 per million input tokens, $20 per million output tokens
    assert result.usage.cost_usd == pytest.approx(1200 * 4 / 1e6 + 300 * 20 / 1e6)
    assert result.model == "claude-opus-5-5"


def test_refusal_fallbacks_are_requested_where_the_model_supports_them() -> None:
    api = FakeApi((200, "triage.json"), (200, "triage.json"))
    _, sleep = no_sleep()

    triage(adapter(api, "claude-opus-5-5"), make_ticket(), sleep)
    triage(adapter(api, "claude-haiku-5-5"), make_ticket(), sleep)

    opus, haiku = api.requests
    assert "server-side-fallback-2026-07-01" in opus.headers["anthropic-beta"]
    assert json.loads(opus.content)["fallbacks"] == "default"
    assert "fallbacks" not in json.loads(haiku.content)


def test_a_model_without_a_known_price_is_refused() -> None:
    with pytest.raises(ValueError, match="price"):
        adapter(FakeApi(), model="claude-unknown-1")


def test_llm_provider_anthropic_selects_the_adapter_and_llm_model() -> None:
    environ = {
        "LLM_PROVIDER": "anthropic",
        "LLM_MODEL": "claude-sonnet-5-5",
        "ANTHROPIC_API_KEY": "test-key",
    }

    llm = make_llm(environ, fixtures={})

    assert isinstance(llm, AnthropicAdapter)
    assert llm.model == "claude-sonnet-5-5"


def test_no_sdk_types_leak_outside_the_adapter() -> None:
    importers = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.split(".")[0] == "anthropic" for name in names):
                importers.add(path.relative_to(SRC).as_posix())

    assert importers == {"llm/anthropic_adapter.py"}
