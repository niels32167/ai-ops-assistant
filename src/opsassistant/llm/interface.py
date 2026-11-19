"""The provider-agnostic LLM interface (ADR-0001).

Adapters only talk to their provider and return raw output plus usage. Validation
against our own schemas always happens here, in our code (ADR-0005), so provider
differences never reach the gates.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class PromptRef:
    name: str
    version: str

    @property
    def id(self) -> str:
        """The prompt version recorded with every output, e.g. ``triage_v1``."""
        return f"{self.name}_{self.version}"


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may propose, as described to the provider."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class LLMRequest:
    prompt: PromptRef
    messages: tuple[Message, ...]
    output_schema: dict[str, Any] | None = None
    tools: tuple[ToolSpec, ...] = ()


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class RawCompletion:
    """What an adapter returns: the provider's output, not yet validated."""

    output: Any
    usage: Usage


class LLMAdapter(Protocol):
    @property
    def model(self) -> str: ...

    def complete(self, request: LLMRequest) -> RawCompletion: ...


@dataclass(frozen=True)
class LLMResult(Generic[T]):
    value: T
    usage: Usage
    latency_ms: float
    model: str
    prompt: PromptRef


class LLMUnavailableError(Exception):
    """A timeout or API error. Adapters raise this; the call is retried with backoff."""


class InvalidModelOutputError(Exception):
    """The model's output did not match the schema. It must not reach a gate or a tool."""

    def __init__(self, prompt: PromptRef, raw_output: Any, error: ValidationError) -> None:
        super().__init__(f"{prompt.id}: model output failed schema validation: {error}")
        self.prompt = prompt
        self.raw_output = raw_output
        self.error = error


@dataclass(frozen=True)
class RetryPolicy:
    """ADR-0005 and the architecture spec's error table."""

    validation_retries: int = 1
    """Invalid output is retried once, with the validation error in the request."""
    unavailable_retries: int = 2
    """Timeouts and API errors are retried twice, with exponential backoff."""
    backoff_seconds: float = 1.0


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cost_usd=a.cost_usd + b.cost_usd,
    )


def _as_text(output: Any) -> str:
    return output if isinstance(output, str) else json.dumps(output)


def complete_structured(
    adapter: LLMAdapter,
    prompt: PromptRef,
    messages: tuple[Message, ...],
    schema: type[T],
    tools: tuple[ToolSpec, ...] = (),
    *,
    sleep: Callable[[float], None],
    retry: RetryPolicy = RetryPolicy(),
) -> LLMResult[T]:
    """Call the model and validate its output against ``schema``, retrying as the
    retry policy says. The returned usage covers every attempt.

    Raises InvalidModelOutputError or LLMUnavailableError when the retries run out.
    """
    usage = Usage(0, 0, 0.0)
    validation_failures = 0
    unavailable_failures = 0
    started = time.perf_counter()
    while True:
        request = LLMRequest(
            prompt=prompt,
            messages=messages,
            output_schema=schema.model_json_schema(),
            tools=tools,
        )
        try:
            raw = adapter.complete(request)
        except LLMUnavailableError:
            unavailable_failures += 1
            if unavailable_failures > retry.unavailable_retries:
                raise
            sleep(retry.backoff_seconds * 2 ** (unavailable_failures - 1))
            continue
        usage = _add(usage, raw.usage)
        try:
            if isinstance(raw.output, str):
                value = schema.model_validate_json(raw.output)
            else:
                value = schema.model_validate(raw.output)
        except ValidationError as error:
            validation_failures += 1
            if validation_failures > retry.validation_retries:
                raise InvalidModelOutputError(prompt, raw.output, error) from error
            messages = (
                *messages,
                Message(role="assistant", content=_as_text(raw.output)),
                Message(
                    role="user",
                    content=(
                        "Your output did not match the schema. Validation errors:\n"
                        f"{error}\nReturn one corrected JSON object only."
                    ),
                ),
            )
            continue
        latency_ms = (time.perf_counter() - started) * 1000
        return LLMResult(
            value=value, usage=usage, latency_ms=latency_ms, model=adapter.model, prompt=prompt
        )
