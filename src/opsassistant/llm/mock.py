"""A deterministic mock adapter. No network, no API key.

Outputs are scripted per prompt name and handed out in order. The mock never judges a
ticket: whatever is scripted is what the model "says", valid or not, so tests can
exercise the validation and the gates.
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


class MockLLM:
    def __init__(self, model: str = "mock") -> None:
        self._model = model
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
        prompt_text = "".join(message.content for message in request.messages)
        output_text = output if isinstance(output, str) else json.dumps(output)
        usage = Usage(
            input_tokens=_approx_tokens(prompt_text),
            output_tokens=_approx_tokens(output_text),
            cost_usd=0.0,
        )
        return RawCompletion(output=output, usage=usage)
