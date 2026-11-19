"""The provider-agnostic LLM interface (ADR-0001).

Adapters only talk to their provider and return raw output plus usage. Validation
against our own schemas always happens here, in our code (ADR-0005), so provider
differences never reach the gates.
"""

from __future__ import annotations

import time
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


class InvalidModelOutputError(Exception):
    """The model's output did not match the schema. It must not reach a gate or a tool."""

    def __init__(self, prompt: PromptRef, raw_output: Any, error: ValidationError) -> None:
        super().__init__(f"{prompt.id}: model output failed schema validation: {error}")
        self.prompt = prompt
        self.raw_output = raw_output
        self.error = error


def complete_structured(
    adapter: LLMAdapter,
    prompt: PromptRef,
    messages: tuple[Message, ...],
    schema: type[T],
    tools: tuple[ToolSpec, ...] = (),
) -> LLMResult[T]:
    """Call the model and validate its output against ``schema``.

    Raises InvalidModelOutputError when validation fails.
    """
    request = LLMRequest(
        prompt=prompt,
        messages=messages,
        output_schema=schema.model_json_schema(),
        tools=tools,
    )
    started = time.perf_counter()
    raw = adapter.complete(request)
    latency_ms = (time.perf_counter() - started) * 1000
    try:
        if isinstance(raw.output, str):
            value = schema.model_validate_json(raw.output)
        else:
            value = schema.model_validate(raw.output)
    except ValidationError as error:
        raise InvalidModelOutputError(prompt, raw.output, error) from error
    return LLMResult(
        value=value, usage=raw.usage, latency_ms=latency_ms, model=adapter.model, prompt=prompt
    )
