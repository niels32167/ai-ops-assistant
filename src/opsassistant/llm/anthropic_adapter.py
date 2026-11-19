"""The Anthropic adapter (ADR-0001). The only module that imports the anthropic SDK.

- Triage asks for structured output (`output_config.format`) with our schema.
- The Resolution step offers the registry's tools. An action is a tool call (at most
  one per turn); a hand-back or an escalation request is JSON text. See tool_calls.py.
- The SDK does not retry: complete_structured owns retries and backoff, so the
  retry policy is the same for every provider.
- Timeouts, connection errors, rate limits and server errors become
  LLMUnavailableError (retried); other rejected requests become ProviderRequestError,
  and a refusal becomes ModelRefusalError (neither is retried).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import anthropic
from anthropic.types.beta import BetaMessage

from opsassistant.llm.interface import (
    LLMRequest,
    LLMUnavailableError,
    ModelRefusalError,
    ProviderRequestError,
    RawCompletion,
    Usage,
)
from opsassistant.llm.tool_calls import action_output, json_text, tool_input_schema

DEFAULT_MODEL = "claude-opus-5-5"
MAX_TOKENS = 16_000
DEFAULT_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float


PRICES = {
    "claude-fable-5-1": Price(10.00, 50.00),
    "claude-opus-5-5": Price(4.00, 20.00),
    "claude-opus-5": Price(5.00, 25.00),
    "claude-sonnet-5-5": Price(2.00, 10.00),
    "claude-sonnet-5": Price(2.00, 10.00),
    "claude-haiku-5-5": Price(0.10, 0.50),
    "claude-opus-4-8": Price(5.00, 25.00),
    "claude-sonnet-4-6": Price(3.00, 15.00),
    "claude-haiku-4-5": Price(1.00, 5.00),
}
"""Anthropic's list prices (October 2026). The cost limit per ticket depends on them,
so a model without a price here is refused rather than counted as free."""

FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset(
    {"claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
)
"""Models that take server-side fallbacks: when a safety classifier declines a request,
the API retries it on a fallback model instead of returning a refusal."""

_RETRYABLE_STATUS = frozenset({408, 409, 429})


class AnthropicAdapter:
    def __init__(
        self, client: anthropic.Anthropic, model: str = DEFAULT_MODEL, max_tokens: int = MAX_TOKENS
    ) -> None:
        if model not in PRICES:
            raise ValueError(f"no price known for model '{model}'; add it to PRICES first")
        self._client = client
        self._model = model
        self._max_tokens = max_tokens

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> AnthropicAdapter:
        """ANTHROPIC_API_KEY (or another credential the SDK finds), LLM_MODEL and
        LLM_TIMEOUT_SECONDS."""
        environ = os.environ if environ is None else environ
        client = anthropic.Anthropic(
            api_key=environ.get("ANTHROPIC_API_KEY") or None,
            timeout=float(environ.get("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
            max_retries=0,
        )
        return cls(client, model=environ.get("LLM_MODEL") or DEFAULT_MODEL)

    @property
    def model(self) -> str:
        return self._model

    def complete(self, request: LLMRequest) -> RawCompletion:
        response = self._send(request)
        usage = self._usage(response)
        if response.stop_reason == "refusal":
            details = response.stop_details
            raise ModelRefusalError(details.category if details else None, usage)
        for block in response.content:
            if block.type == "tool_use":
                return RawCompletion(
                    output=action_output(block.name, dict(block.input)), usage=usage
                )
        text = "".join(block.text for block in response.content if block.type == "text")
        return RawCompletion(output=json_text(text), usage=usage)

    def _send(self, request: LLMRequest) -> BetaMessage:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        messages: list[Any] = [
            {"role": m.role, "content": m.content} for m in request.messages if m.role != "system"
        ]
        tools: Any = anthropic.omit
        tool_choice: Any = anthropic.omit
        output_config: Any = anthropic.omit
        if request.tools:
            tools = [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "input_schema": tool_input_schema(spec.input_schema),
                }
                for spec in request.tools
            ]
            tool_choice = {"type": "auto", "disable_parallel_tool_use": True}
        elif request.output_schema is not None:
            schema = anthropic.transform_schema(request.output_schema)
            output_config = {"format": {"type": "json_schema", "schema": schema}}
        fallback = self._model in FALLBACK_MODELS
        try:
            return self._client.beta.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system or anthropic.omit,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                output_config=output_config,
                betas=[FALLBACK_BETA] if fallback else anthropic.omit,
                fallbacks="default" if fallback else anthropic.omit,
            )
        except anthropic.APIConnectionError as error:  # includes timeouts
            raise LLMUnavailableError(f"{type(error).__name__}: {error}") from error
        except anthropic.APIStatusError as error:
            status = error.status_code
            if status in _RETRYABLE_STATUS or status >= 500:
                raise LLMUnavailableError(f"HTTP {status}: {error.message}") from error
            raise ProviderRequestError(f"HTTP {status}: {error.message}") from error

    def _usage(self, response: BetaMessage) -> Usage:
        # With a fallback, another model may have answered; price what actually ran.
        price = PRICES.get(response.model, PRICES[self._model])
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
        return Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=(input_tokens * price.input + output_tokens * price.output) / 1_000_000,
        )
