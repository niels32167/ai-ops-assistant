"""How a real provider's native output maps onto what the Resolution step validates.

Shared by the provider adapters, so every provider proposes actions the same way:

- An action is a native tool call. Each tool's input schema gains two fields, the
  model's reason and the runbook chunks it relies on; the adapter splits them off
  again, so the tool's own arguments stay exactly as the registry defines them.
- Anything else (a hand-back or an escalation request) is a JSON object in text.

Nothing here validates. The output still goes through our schemas (ADR-0005).
"""

from __future__ import annotations

import copy
import re
from typing import Any

REASON = "reason"
SOURCES = "source_chunk_ids"

_META_PROPERTIES: dict[str, Any] = {
    REASON: {"type": "string", "description": "Why this action, in one or two sentences."},
    SOURCES: {
        "type": "array",
        "items": {"type": "string"},
        "description": "The runbook chunk IDs this action follows, e.g. RB-002#checks.",
    },
}

_FENCED = re.compile(r"^\s*```(?:json)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL)


def tool_input_schema(args_schema: dict[str, Any]) -> dict[str, Any]:
    """A registry tool's argument schema plus the reason and source fields."""
    schema = copy.deepcopy(args_schema)
    properties = schema.setdefault("properties", {})
    if clash := set(properties) & set(_META_PROPERTIES):
        raise ValueError(f"tool arguments may not be named {sorted(clash)}")
    properties.update(copy.deepcopy(_META_PROPERTIES))
    schema["required"] = [*schema.get("required", []), REASON]
    return schema


def action_output(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """A native tool call as the Resolution step's action decision."""
    args = dict(arguments)
    return {
        "kind": "action",
        "tool": tool,
        "args": args,
        "reason": args.pop(REASON, ""),
        "source_chunk_ids": args.pop(SOURCES, []),
    }


def json_text(text: str) -> str:
    """The JSON object in a text answer, without a markdown code fence around it."""
    match = _FENCED.match(text)
    return match.group(1) if match else text.strip()
