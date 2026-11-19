"""Deterministic mock adapters. No network, no API key.

The mocks never judge a ticket: whatever they are given is what the model "says",
valid or not, so the validation, the gates and the limits can be exercised.

- MockLLM is scripted per test: outputs per prompt name, handed out in order. A
  scripted exception is raised instead of answering, e.g. LLMUnavailableError.
- FixtureLLM answers from per-ticket fixtures for the demo and the evaluation. It
  keeps no state: the answer depends only on the ticket, the prompt and how many
  turns the request already holds, so a ticket can resume in another process.
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from typing import Any

from opsassistant.llm.interface import LLMRequest, RawCompletion, Usage


class MockScriptExhaustedError(Exception):
    """The workflow asked the mock for more outputs than were scripted."""


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _usage(request: LLMRequest, output: Any, cost_per_1k_tokens: float) -> Usage:
    prompt_text = "".join(message.content for message in request.messages)
    output_text = output if isinstance(output, str) else json.dumps(output)
    input_tokens = _approx_tokens(prompt_text)
    output_tokens = _approx_tokens(output_text)
    return Usage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=(input_tokens + output_tokens) / 1000 * cost_per_1k_tokens,
    )


class MockLLM:
    def __init__(self, model: str = "mock", cost_per_1k_tokens: float = 0.0) -> None:
        self._model = model
        self._cost_per_1k_tokens = cost_per_1k_tokens
        self._scripts: dict[str, deque[Any]] = defaultdict(deque)
        self.requests: list[LLMRequest] = []

    @property
    def model(self) -> str:
        return self._model

    def script(self, prompt_name: str, *outputs: Any) -> None:
        """Queue outputs for a prompt, e.g. ``script("triage", {...})``."""
        self._scripts[prompt_name].extend(outputs)

    def complete(self, request: LLMRequest) -> RawCompletion:
        self.requests.append(request)
        queue = self._scripts[request.prompt.name]
        if not queue:
            raise MockScriptExhaustedError(f"no scripted output left for '{request.prompt.name}'")
        output = queue.popleft()
        if isinstance(output, Exception):
            raise output
        return RawCompletion(output=output, usage=_usage(request, output, self._cost_per_1k_tokens))


Fixtures = dict[str, dict[str, list[Any]]]
"""ticket ID -> prompt name -> the output for each turn."""


class FixtureLLM:
    def __init__(self, fixtures: Fixtures, model: str = "mock") -> None:
        self._fixtures = fixtures
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    def complete(self, request: LLMRequest) -> RawCompletion:
        ticket = request.ticket_id or ""
        outputs = self._fixtures.get(ticket, {}).get(request.prompt.name)
        if not outputs:
            raise MockScriptExhaustedError(f"no fixture for {ticket} / {request.prompt.name}")
        turn = sum(1 for message in request.messages if message.role == "assistant")
        if turn >= len(outputs):
            raise MockScriptExhaustedError(
                f"fixture for {ticket} / {request.prompt.name} has no turn {turn}"
            )
        output = outputs[turn]
        return RawCompletion(output=output, usage=_usage(request, output, 0.0))
