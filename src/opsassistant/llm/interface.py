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
    ticket_id: str | None = None
    """Metadata for logging and the fixture mock; never sent to a provider."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
        )


@dataclass(frozen=True)
class Price:
    """A model's price in US dollars per million tokens."""

    input: float
    output: float

    def usage(self, input_tokens: int, output_tokens: int) -> Usage:
        return Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=(input_tokens * self.input + output_tokens * self.output) / 1_000_000,
        )


def retryable_status(status: int) -> bool:
    """HTTP statuses that mean "try again later": timeouts, conflicts, rate limits and
    server errors. Adapters raise LLMUnavailableError for these."""
    return status in (408, 409, 429) or status >= 500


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


class LLMCallError(Exception):
    """A model call that failed for good, after its retries."""

    usage: Usage = Usage()
    """What the failed attempts used; they still count against the ticket's budget."""

    def describe(self) -> str:
        raise NotImplementedError

    def detail(self) -> str | None:
        """More than describe() says, for the audit trail; None when there is no more."""
        return None


class LLMUnavailableError(LLMCallError):
    """A timeout or API error. Adapters raise this; the call is retried with backoff."""

    def describe(self) -> str:
        return f"The LLM provider was unavailable after retries: {self}"


class ProviderRequestError(LLMCallError):
    """The provider rejected the request (bad key, bad parameters). Not retried."""

    def describe(self) -> str:
        return f"The LLM provider rejected the request: {self}"


class ModelRefusalError(LLMCallError):
    """The model declined to answer. Not retried; the ticket goes to a human."""

    def __init__(self, category: str | None, usage: Usage) -> None:
        super().__init__(f"the model declined to answer (category: {category or 'unknown'})")
        self.category = category
        self.usage = usage

    def describe(self) -> str:
        return f"The model declined to answer (category: {self.category or 'unknown'})."


class InvalidModelOutputError(LLMCallError):
    """The model's output did not match the schema. It must not reach a gate or a tool."""

    def __init__(self, prompt: PromptRef, raw_output: Any, error: ValidationError) -> None:
        super().__init__(f"{prompt.id}: model output failed schema validation: {error}")
        self.prompt = prompt
        self.raw_output = raw_output
        self.error = error

    def describe(self) -> str:
        return f"The model returned invalid output for {self.prompt.id}, also after a retry."

    def detail(self) -> str:
        """What failed validation on the last try and what the model returned there."""
        return "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'output'}: {e['msg']}, "
            f"got {_excerpt(e['input'])}"
            for e in self.error.errors(include_url=False)
        )


DETAIL_EXCERPT_CHARS = 200
"""How much of a model's invalid output an error detail quotes."""


def _excerpt(value: Any) -> str:
    text = repr(value)
    if len(text) <= DETAIL_EXCERPT_CHARS:
        return text
    return f"{text[:DETAIL_EXCERPT_CHARS]}... ({len(text)} characters)"


@dataclass(frozen=True)
class RetryPolicy:
    """ADR-0005 and the architecture spec's error table."""

    validation_retries: int = 1
    """Invalid output is retried once, with the validation error in the request."""
    unavailable_retries: int = 2
    """Timeouts and API errors are retried twice, with exponential backoff."""
    backoff_seconds: float = 1.0


RETRY_POLICY = RetryPolicy()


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
    ticket_id: str | None = None,
) -> LLMResult[T]:
    """Call the model and validate its output against ``schema``, retrying as
    RETRY_POLICY says. The returned usage covers every attempt.

    Raises InvalidModelOutputError or LLMUnavailableError when the retries run out;
    the error carries the usage of the failed attempts.
    """
    retry = RETRY_POLICY
    usage = Usage()
    validation_failures = 0
    unavailable_failures = 0
    started = time.perf_counter()
    while True:
        request = LLMRequest(
            prompt=prompt,
            messages=messages,
            output_schema=schema.model_json_schema(),
            tools=tools,
            ticket_id=ticket_id,
        )
        try:
            raw = adapter.complete(request)
        except LLMUnavailableError as error:
            unavailable_failures += 1
            if unavailable_failures > retry.unavailable_retries:
                error.usage = usage
                raise
            sleep(retry.backoff_seconds * 2 ** (unavailable_failures - 1))
            continue
        except LLMCallError as error:
            error.usage = usage + error.usage
            raise
        usage += raw.usage
        try:
            if isinstance(raw.output, str):
                value = schema.model_validate_json(raw.output)
            else:
                value = schema.model_validate(raw.output)
        except ValidationError as error:
            validation_failures += 1
            if validation_failures > retry.validation_retries:
                invalid = InvalidModelOutputError(prompt, raw.output, error)
                invalid.usage = usage
                raise invalid from error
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
