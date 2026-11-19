"""The tool registry (ADR-0009): one place that defines each tool's argument schema,
risk level and behaviour.

Tools accept only schema-validated arguments. None of them takes a free-form command.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opsassistant.clock import Clock
from opsassistant.models import RiskLevel, StrictModel, ToolResult, Visibility
from opsassistant.tools.simulated_env import SimulatedEstate

ASSISTANT_AUTHOR = "assistant"


@dataclass(frozen=True)
class ToolContext:
    estate: SimulatedEstate
    clock: Clock


class ToolArgs(StrictModel):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    risk: RiskLevel
    args_model: type[ToolArgs]
    execute: Callable[[Any, ToolContext], ToolResult]


class PostTicketCommentArgs(ToolArgs):
    ticket_id: str
    text: str
    visibility: Visibility


def _post_ticket_comment(args: PostTicketCommentArgs, ctx: ToolContext) -> ToolResult:
    comment = ctx.estate.add_comment(
        ticket_id=args.ticket_id,
        author=ASSISTANT_AUTHOR,
        text=args.text,
        visibility=args.visibility,
        at=ctx.clock.now(),
    )
    return ToolResult(
        ok=True,
        output={"ticket_id": args.ticket_id, "visibility": comment.visibility.value},
    )


POST_TICKET_COMMENT = Tool(
    name="post_ticket_comment",
    risk=RiskLevel.low,
    args_model=PostTicketCommentArgs,
    execute=_post_ticket_comment,
)


class ToolRegistry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def get(self, name: str) -> Tool:
        return self._tools[name]


def default_registry() -> ToolRegistry:
    return ToolRegistry([POST_TICKET_COMMENT])
