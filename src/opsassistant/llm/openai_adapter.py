"""The OpenAI-family adapter (ADR-0001): Azure OpenAI and OpenAI.

Both speak the same Chat Completions API through the same SDK; only the client
differs (endpoint, API version and credentials). For Azure, the model is the
deployment name. This is the only module that imports the openai SDK.

- Triage asks for structured output (`response_format` with our JSON schema).
- The Resolution step offers the registry's tools. An action is a tool call (parallel
  calls are off); a hand-back or an escalation request is JSON text. See tool_calls.py.
- The SDK does not retry: complete_structured owns retries and backoff.
- Prices come from configuration: a deployment name says nothing about its model's
  price, and a missing price must not make the cost limit read zero.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any

import openai
from openai.types.chat import ChatCompletion

from opsassistant.llm.interface import (
    LLMRequest,
    LLMUnavailableError,
    ModelRefusalError,
    Price,
    ProviderRequestError,
    RawCompletion,
    retryable_status,
)
from opsassistant.llm.tool_calls import action_output, json_text, tool_input_schema

MAX_COMPLETION_TOKENS = 16_000
DEFAULT_TIMEOUT_SECONDS = 60.0


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is not set; see .env.example")
    return value


class OpenAIAdapter:
    def __init__(
        self,
        client: openai.OpenAI,
        model: str,
        price: Price,
        max_completion_tokens: int = MAX_COMPLETION_TOKENS,
    ) -> None:
        self._client = client
        self._model = model
        self._price = price
        self._max_completion_tokens = max_completion_tokens

    @classmethod
    def from_env(cls, provider: str, environ: Mapping[str, str] | None = None) -> OpenAIAdapter:
        """provider is "openai" (OPENAI_API_KEY) or "azure_openai" (AZURE_OPENAI_API_KEY,
        AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION). Both need LLM_MODEL (the
        deployment name on Azure), LLM_PRICE_INPUT_PER_MTOK and LLM_PRICE_OUTPUT_PER_MTOK.
        Raises ValueError when a setting is missing."""
        environ = os.environ if environ is None else environ
        model = _required(environ, "LLM_MODEL")
        price = Price(
            input=float(_required(environ, "LLM_PRICE_INPUT_PER_MTOK")),
            output=float(_required(environ, "LLM_PRICE_OUTPUT_PER_MTOK")),
        )
        timeout = float(environ.get("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
        client: openai.OpenAI
        if provider == "azure_openai":
            client = openai.AzureOpenAI(
                api_key=_required(environ, "AZURE_OPENAI_API_KEY"),
                azure_endpoint=_required(environ, "AZURE_OPENAI_ENDPOINT"),
                api_version=_required(environ, "AZURE_OPENAI_API_VERSION"),
                timeout=timeout,
                max_retries=0,
            )
        else:
            client = openai.OpenAI(
                api_key=_required(environ, "OPENAI_API_KEY"), timeout=timeout, max_retries=0
            )
        return cls(client, model=model, price=price)

    @property
    def model(self) -> str:
        return self._model

    def complete(self, request: LLMRequest) -> RawCompletion:
        response = self._send(request)
        usage = (
            self._price.usage(response.usage.prompt_tokens, response.usage.completion_tokens)
            if response.usage
            else self._price.usage(0, 0)
        )
        choice = response.choices[0]
        message = choice.message
        if message.refusal or choice.finish_reason == "content_filter":
            raise ModelRefusalError(choice.finish_reason, usage)
        for call in message.tool_calls or []:
            if call.type != "function":
                continue
            try:
                arguments = json.loads(call.function.arguments)
            except json.JSONDecodeError:
                # Not even JSON: hand the raw text on, so validation fails and the
                # model gets the error back.
                return RawCompletion(output=call.function.arguments, usage=usage)
            return RawCompletion(output=action_output(call.function.name, arguments), usage=usage)
        return RawCompletion(output=json_text(message.content or ""), usage=usage)

    def _send(self, request: LLMRequest) -> ChatCompletion:
        messages: list[Any] = [{"role": m.role, "content": m.content} for m in request.messages]
        tools: Any = openai.omit
        tool_choice: Any = openai.omit
        parallel_tool_calls: Any = openai.omit
        response_format: Any = openai.omit
        if request.tools:
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": tool_input_schema(spec.input_schema),
                    },
                }
                for spec in request.tools
            ]
            tool_choice = "auto"
            parallel_tool_calls = False
        elif request.output_schema is not None:
            # Not strict: strict mode needs every field required, and our validation
            # is the real check anyway (ADR-0005).
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.prompt.name,
                    "schema": request.output_schema,
                    "strict": False,
                },
            }
        try:
            return self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_completion_tokens=self._max_completion_tokens,
                tools=tools,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                response_format=response_format,
            )
        except openai.APIConnectionError as error:  # includes timeouts
            raise LLMUnavailableError(f"{type(error).__name__}: {error}") from error
        except openai.APIStatusError as error:
            status = error.status_code
            if retryable_status(status):
                raise LLMUnavailableError(f"HTTP {status}: {error.message}") from error
            raise ProviderRequestError(f"HTTP {status}: {error.message}") from error
