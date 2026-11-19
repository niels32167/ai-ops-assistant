"""The tool registry (ADR-0009): one place that defines each tool's argument schema,
allow-list checks, risk level and behaviour.

Tools accept only schema-validated arguments. None of them takes a free-form command.
A proposal that fails validation never reaches the action gate; the error goes back
to the model instead.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from opsassistant.clock import Clock
from opsassistant.guardrails.pii import redact
from opsassistant.llm.interface import ToolSpec
from opsassistant.models import ProposedAction, RiskLevel, StrictModel, ToolResult, Visibility
from opsassistant.tools.simulated_env import SimulatedEstate

ASSISTANT_AUTHOR = "assistant"


class ToolError(Exception):
    """A proposal the registry refuses: unknown tool, bad arguments or not allow-listed."""


@dataclass(frozen=True)
class ToolContext:
    estate: SimulatedEstate
    clock: Clock
    current_ticket_id: str


class ToolArgs(StrictModel):
    pass


def _no_check(args: Any, ctx: ToolContext) -> None:
    return None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    risk: RiskLevel
    args_model: type[ToolArgs]
    execute: Callable[[Any, ToolContext], ToolResult]
    check: Callable[[Any, ToolContext], None] = _no_check
    """Allow-list checks against the estate. Raises ToolError."""

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=f"{self.description} (risk: {self.risk.value})",
            input_schema=self.args_model.model_json_schema(),
        )


# Allow-list checks shared by several tools


def _check_current_ticket(ticket_id: str, ctx: ToolContext) -> None:
    if ticket_id != ctx.current_ticket_id:
        raise ToolError(
            f"ticket_id '{ticket_id}' is not allowed: only the current ticket "
            f"'{ctx.current_ticket_id}' may be used."
        )


def _check_host(host: str, ctx: ToolContext) -> None:
    if host not in ctx.estate.state.hosts:
        raise ToolError(f"host '{host}' is not a known host.")


# get_ticket


class GetTicketArgs(ToolArgs):
    ticket_id: str


def _get_ticket(args: GetTicketArgs, ctx: ToolContext) -> ToolResult:
    ticket = ctx.estate.ticket(args.ticket_id)
    comments = [
        {"author": c.author, "visibility": c.visibility.value, "text": redact(c.text).text}
        for c in ctx.estate.comments(args.ticket_id)
    ]
    return ToolResult(
        ok=True,
        output={
            "ticket_id": ticket.id,
            "requester": ticket.requester,
            "subject": redact(ticket.subject).text,
            "body": redact(ticket.body).text,
            "comments": comments,
        },
    )


GET_TICKET = Tool(
    name="get_ticket",
    description="Read the current ticket and its comments.",
    risk=RiskLevel.read,
    args_model=GetTicketArgs,
    execute=_get_ticket,
    check=lambda args, ctx: _check_current_ticket(args.ticket_id, ctx),
)


# get_service_status


class GetServiceStatusArgs(ToolArgs):
    host: str
    service: str


def _check_service(args: GetServiceStatusArgs, ctx: ToolContext) -> None:
    _check_host(args.host, ctx)
    if args.service not in ctx.estate.state.hosts[args.host].services:
        raise ToolError(f"service '{args.service}' does not run on host '{args.host}'.")


def _get_service_status(args: GetServiceStatusArgs, ctx: ToolContext) -> ToolResult:
    host = ctx.estate.state.hosts[args.host]
    return ToolResult(
        ok=True,
        output={
            "host": host.name,
            "env": host.env,
            "service": args.service,
            "status": host.services[args.service],
        },
    )


GET_SERVICE_STATUS = Tool(
    name="get_service_status",
    description="Read whether a service on a host is running, stopped or failed.",
    risk=RiskLevel.read,
    args_model=GetServiceStatusArgs,
    execute=_get_service_status,
    check=_check_service,
)


# check_disk_usage


class CheckDiskUsageArgs(ToolArgs):
    host: str


def _check_disk_usage(args: CheckDiskUsageArgs, ctx: ToolContext) -> ToolResult:
    host = ctx.estate.state.hosts[args.host]
    return ToolResult(
        ok=True,
        output={"host": host.name, "env": host.env, "disk_used_percent": host.disk_used_percent},
    )


CHECK_DISK_USAGE = Tool(
    name="check_disk_usage",
    description="Read how full the disk on a host is.",
    risk=RiskLevel.read,
    args_model=CheckDiskUsageArgs,
    execute=_check_disk_usage,
    check=lambda args, ctx: _check_host(args.host, ctx),
)


# post_ticket_comment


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
    description=(
        "Post a comment on the current ticket: 'internal' for analysts, 'public' for the "
        "requester. A public reply always needs an approval request."
    ),
    risk=RiskLevel.low,
    args_model=PostTicketCommentArgs,
    execute=_post_ticket_comment,
    check=lambda args, ctx: _check_current_ticket(args.ticket_id, ctx),
)


class ToolRegistry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(tool.spec() for tool in self._tools.values())

    def validate(self, action: ProposedAction, ctx: ToolContext) -> tuple[Tool, ToolArgs]:
        """Check a proposal against the tool's schema and allow-lists. Raises ToolError."""
        tool = self._tools.get(action.tool)
        if tool is None:
            raise ToolError(f"unknown tool '{action.tool}'. Known tools: {sorted(self._tools)}.")
        try:
            args = tool.args_model.model_validate(action.args)
        except ValidationError as error:
            raise ToolError(f"invalid arguments for {tool.name}: {error}") from error
        tool.check(args, ctx)
        return tool, args


def default_registry() -> ToolRegistry:
    return ToolRegistry([GET_TICKET, GET_SERVICE_STATUS, CHECK_DISK_USAGE, POST_TICKET_COMMENT])
