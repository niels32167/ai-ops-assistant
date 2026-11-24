"""Issue 15: contract tests for the OpenAI-family adapter (Azure OpenAI and OpenAI).

The same cases as the Anthropic contract tests. Each runs once with the OpenAI client
and once with the Azure OpenAI client: both use the Responses API, only the endpoint
and the credentials differ. The real SDK talks to a mock HTTP transport; no test makes
a live call.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import httpx2
import openai
import pytest
from fake_api import FakeApi, no_sleep
from scenario import make_ticket, triage_output

from opsassistant.app import make_llm
from opsassistant.llm.interface import (
    InvalidModelOutputError,
    LLMUnavailableError,
    ModelRefusalError,
    Price,
    ProviderRequestError,
)
from opsassistant.llm.openai_adapter import OpenAIAdapter
from opsassistant.models import Category, TriageResult
from opsassistant.tools.registry import default_registry
from opsassistant.workflow.resolution import ActionDecision, HandBack, ResolutionState, resolve
from opsassistant.workflow.triage import PROMPT as TRIAGE_PROMPT
from opsassistant.workflow.triage import triage

FIXTURES = Path(__file__).parent / "fixtures" / "openai"
PRICE = Price(input=2.0, output=8.0)
AZURE_ENDPOINT = "https://ops-test.openai.azure.com"


@pytest.fixture(params=["openai", "azure_openai"])
def client_kind(request: pytest.FixtureRequest) -> Iterator[str]:
    yield str(request.param)


def fake_api(*responses: tuple[int, str] | Exception) -> FakeApi:
    return FakeApi(FIXTURES, *responses)


def adapter(api: FakeApi, kind: str, model: str = "ops-deployment") -> OpenAIAdapter:
    client: openai.OpenAI
    if kind == "azure_openai":
        client = openai.AzureOpenAI(
            api_key="test-key",
            azure_endpoint=AZURE_ENDPOINT,
            api_version="2024-10-21",
            http_client=api.http_client(),
            max_retries=0,
        )
    else:
        client = openai.OpenAI(api_key="test-key", http_client=api.http_client(), max_retries=0)
    return OpenAIAdapter(client, model=model, price=PRICE)


def resolution_state() -> ResolutionState:
    return ResolutionState(
        ticket=make_ticket(), triage=TriageResult.model_validate(triage_output())
    )


# Structured triage


def test_a_structured_triage_result(client_kind: str) -> None:
    api = fake_api((200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api, client_kind), make_ticket(), sleep)

    assert result.value.category is Category.infrastructure
    body = api.body()
    assert body["instructions"] == TRIAGE_PROMPT.text
    assert [m["role"] for m in body["input"]] == ["user"]
    output_format = body["text"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["name"] == "triage"
    assert "category" in output_format["schema"]["properties"]
    assert body["store"] is False  # the redacted ticket is not kept by the provider
    assert "tools" not in body


def test_the_endpoint_follows_the_client(client_kind: str) -> None:
    api = fake_api((200, "triage.json"))
    _, sleep = no_sleep()

    triage(adapter(api, client_kind, model="ops-deployment"), make_ticket(), sleep)

    url = api.requests[0].url
    assert url.path.endswith("/responses")
    assert api.body()["model"] == "ops-deployment"
    if client_kind == "azure_openai":
        assert str(url).startswith(AZURE_ENDPOINT)
        assert url.params["api-version"] == "2024-10-21"


# The Resolution step


def test_a_tool_call_becomes_a_proposed_action(client_kind: str) -> None:
    api = fake_api((200, "tool_call.json"))
    _, sleep = no_sleep()
    specs = default_registry().specs()

    result = resolve(adapter(api, client_kind), resolution_state(), specs, sleep)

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
    assert disk["type"] == "function"
    assert set(disk["parameters"]["properties"]) == {"host", "reason", "source_chunk_ids"}
    assert body["tool_choice"] == "auto"
    assert body["parallel_tool_calls"] is False
    assert "text" not in body


def test_a_hand_back_comes_back_as_json_text(client_kind: str) -> None:
    api = fake_api((200, "hand_back.json"))
    _, sleep = no_sleep()

    result = resolve(
        adapter(api, client_kind), resolution_state(), default_registry().specs(), sleep
    )

    assert isinstance(result.value.root, HandBack)


# Failures


def test_invalid_output_surfaces_as_a_validation_failure(client_kind: str) -> None:
    api = fake_api((200, "triage_invalid.json"), (200, "triage_invalid.json"))
    _, sleep = no_sleep()

    with pytest.raises(InvalidModelOutputError) as raised:
        triage(adapter(api, client_kind), make_ticket(), sleep)

    assert len(api.requests) == 2
    retry = api.body()
    assert [m["role"] for m in retry["input"]] == ["user", "assistant", "user"]
    assert raised.value.usage.input_tokens == 2200


def test_a_timeout_is_retried_with_backoff_then_unavailable(client_kind: str) -> None:
    timeout = httpx2.ReadTimeout("timed out")
    api = fake_api(timeout, timeout, timeout)
    slept, sleep = no_sleep()

    with pytest.raises(LLMUnavailableError):
        triage(adapter(api, client_kind), make_ticket(), sleep)

    assert len(api.requests) == 3
    assert slept == [1.0, 2.0]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_rate_limits_and_server_errors_are_retried(client_kind: str, status: int) -> None:
    api = fake_api((status, "error_server.json"), (200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api, client_kind), make_ticket(), sleep)

    assert result.value.category is Category.infrastructure
    assert len(api.requests) == 2


def test_a_rejected_request_is_not_retried(client_kind: str) -> None:
    api = fake_api((401, "error_authentication.json"))
    _, sleep = no_sleep()

    with pytest.raises(ProviderRequestError) as raised:
        triage(adapter(api, client_kind), make_ticket(), sleep)

    assert len(api.requests) == 1
    assert "401" in raised.value.describe()


def test_a_refusal_is_not_retried_and_keeps_its_usage(client_kind: str) -> None:
    api = fake_api((200, "refusal.json"))
    _, sleep = no_sleep()

    with pytest.raises(ModelRefusalError) as raised:
        triage(adapter(api, client_kind), make_ticket(), sleep)

    assert len(api.requests) == 1
    assert raised.value.usage.input_tokens == 900


# Usage, cost and configuration


def test_usage_and_cost_come_from_the_response_and_the_configured_price(
    client_kind: str,
) -> None:
    api = fake_api((200, "triage.json"))
    _, sleep = no_sleep()

    result = triage(adapter(api, client_kind), make_ticket(), sleep)

    assert result.usage.input_tokens == 1200
    assert result.usage.output_tokens == 300
    assert result.usage.cost_usd == pytest.approx(1200 * 2.0 / 1e6 + 300 * 8.0 / 1e6)


def test_llm_provider_openai_needs_a_model_and_a_price() -> None:
    environ = {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "test-key", "LLM_MODEL": "m"}

    with pytest.raises(SystemExit, match="LLM_PRICE_INPUT_PER_MTOK"):
        make_llm(environ, fixtures={})
    with pytest.raises(SystemExit, match="LLM_MODEL"):
        make_llm({"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "test-key"}, fixtures={})


@pytest.mark.parametrize(
    ("environ", "missing"),
    [
        ({"LLM_PROVIDER": "openai"}, None),
        ({"LLM_PROVIDER": "azure_openai", "AZURE_OPENAI_API_KEY": "k"}, "AZURE_OPENAI_ENDPOINT"),
    ],
)
def test_llm_provider_selects_the_adapter(environ: dict[str, str], missing: str | None) -> None:
    configured = {
        "OPENAI_API_KEY": "test-key",
        "AZURE_OPENAI_API_KEY": "test-key",
        "AZURE_OPENAI_ENDPOINT": AZURE_ENDPOINT,
        "AZURE_OPENAI_API_VERSION": "2024-10-21",
        "LLM_MODEL": "ops-deployment",
        "LLM_PRICE_INPUT_PER_MTOK": "2.0",
        "LLM_PRICE_OUTPUT_PER_MTOK": "8.0",
    }
    llm = make_llm({**configured, **environ}, fixtures={})
    assert isinstance(llm, OpenAIAdapter)
    assert llm.model == "ops-deployment"

    if missing:
        incomplete = {k: v for k, v in {**configured, **environ}.items() if k != missing}
        with pytest.raises(SystemExit, match=missing):
            make_llm(incomplete, fixtures={})


def test_an_empty_timeout_setting_counts_as_not_set() -> None:
    """The Makefile exports every provider setting, so one .env lacks arrives empty."""
    environ = {
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": "test-key",
        "LLM_MODEL": "m",
        "LLM_PRICE_INPUT_PER_MTOK": "2.0",
        "LLM_PRICE_OUTPUT_PER_MTOK": "8.0",
        "LLM_TIMEOUT_SECONDS": "",
    }

    assert isinstance(make_llm(environ, fixtures={}), OpenAIAdapter)


def test_the_request_carries_no_sampling_settings(client_kind: str) -> None:
    api = fake_api((200, "triage.json"))
    _, sleep = no_sleep()

    triage(adapter(api, client_kind), make_ticket(), sleep)

    body = api.body()
    assert "temperature" not in body
    assert body["max_output_tokens"] > 0
    assert json.dumps(body).count("test-key") == 0


def test_no_sdk_types_leak_outside_the_adapter() -> None:
    src = Path(__file__).parent.parent / "src" / "opsassistant"
    importers = {
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if any(
            line.strip().startswith(("import openai", "from openai"))
            for line in path.read_text(encoding="utf-8").splitlines()
        )
    }

    assert importers == {"llm/openai_adapter.py"}
