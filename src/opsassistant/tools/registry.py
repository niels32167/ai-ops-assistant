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
from opsassistant.knowledge.retriever import KnowledgeBase, runbook_ids_in, whole_runbooks
from opsassistant.llm.interface import ToolSpec
from opsassistant.models import (
    ActionTarget,
    ProposedAction,
    RiskLevel,
    StrictModel,
    ToolResult,
    Visibility,
)
from opsassistant.tools.simulated_env import SimulatedEstate

ASSISTANT_AUTHOR = "assistant"


class ToolError(Exception):
    """A proposal the registry refuses: unknown tool, bad arguments or not allow-listed."""


@dataclass(frozen=True)
class ToolContext:
    estate: SimulatedEstate
    clock: Clock
    knowledge: KnowledgeBase
    current_ticket_id: str


class ToolArgs(StrictModel):
    pass


def _no_check(args: Any, ctx: ToolContext) -> None:
    return None


def _no_target(args: Any, ctx: ToolContext) -> ActionTarget:
    return ActionTarget()


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    risk: RiskLevel
    args_model: type[ToolArgs]
    execute: Callable[[Any, ToolContext], ToolResult]
    check: Callable[[Any, ToolContext], None] = _no_check
    """Allow-list checks against the estate. Raises ToolError."""
    target: Callable[[Any, ToolContext], ActionTarget] = _no_target
    """The hosts, groups and environment the action touches."""
    dry_run: Callable[[Any, ToolContext], dict[str, Any]] | None = None
    """Write tools only: report what would change, without changing it. Raises ToolError."""

    def __post_init__(self) -> None:
        if self.is_write and self.dry_run is None:
            raise ValueError(f"write tool {self.name} needs a dry-run")
        if not self.is_write and self.dry_run is not None:
            raise ValueError(f"read tool {self.name} must not have a dry-run")

    @property
    def is_write(self) -> bool:
        return self.risk is not RiskLevel.read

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


def _check_user(user_id: str, ctx: ToolContext) -> None:
    if user_id not in ctx.estate.state.users:
        raise ToolError(f"user '{user_id}' is not a known user.")


def _unreachable(host: str, ctx: ToolContext) -> ToolResult | None:
    if ctx.estate.state.hosts[host].reachable:
        return None
    return ToolResult(ok=False, output={"host": host, "error": f"host {host} is unreachable"})


def _host_target(host: str, ctx: ToolContext) -> ActionTarget:
    return ActionTarget(env=ctx.estate.state.hosts[host].env, hosts=[host])


# search_runbooks


class SearchRunbooksArgs(ToolArgs):
    query: str
    systems: list[str] | None = None
    tags: list[str] | None = None


def _search_runbooks(args: SearchRunbooksArgs, ctx: ToolContext) -> ToolResult:
    """Every section of each runbook among the top 3 hits. A section that matched has
    its score; the others have none. A runbook the query names by ID comes first,
    whatever the filters, so the model can follow one runbook's reference to another."""
    hits = ctx.knowledge.search(args.query, k=3, systems=args.systems, tags=args.tags)
    scores = {hit.chunk.chunk_id: hit.score for hit in hits}
    return ToolResult(
        ok=True,
        output={
            "results": [
                {
                    "chunk_id": chunk.chunk_id,
                    "title": chunk.title,
                    "section": chunk.section,
                    "score": scores.get(chunk.chunk_id),
                    "text": chunk.text,
                }
                for chunk in whole_runbooks(ctx.knowledge, hits, runbook_ids_in(args.query))
            ]
        },
    )


SEARCH_RUNBOOKS = Tool(
    name="search_runbooks",
    description=(
        "Search the runbooks; optional filters on systems and tags. Name a runbook ID "
        "such as RB-002 in the query to get that runbook first. Returns every section "
        "of each runbook found; only the sections that matched have a score."
    ),
    risk=RiskLevel.read,
    args_model=SearchRunbooksArgs,
    execute=_search_runbooks,
)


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
    if failure := _unreachable(args.host, ctx):
        return failure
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
    target=lambda args, ctx: _host_target(args.host, ctx),
)


# check_disk_usage


class CheckDiskUsageArgs(ToolArgs):
    host: str


def _check_disk_usage(args: CheckDiskUsageArgs, ctx: ToolContext) -> ToolResult:
    if failure := _unreachable(args.host, ctx):
        return failure
    host = ctx.estate.state.hosts[args.host]
    folders = sorted(host.temp_files.items(), key=lambda item: item[1].size_mb, reverse=True)
    return ToolResult(
        ok=True,
        output={
            "host": host.name,
            "env": host.env,
            "disk_size_mb": host.disk_size_mb,
            "disk_used_percent": host.disk_used_percent,
            # The largest directories RB-002 asks about, as far as the assistant may act
            # on them: the temp folders clear_temp_files is allowed to empty.
            "temp_folders": [
                {"path": path, "files": temp.count, "size_mb": temp.size_mb}
                for path, temp in folders
            ],
        },
    )


CHECK_DISK_USAGE = Tool(
    name="check_disk_usage",
    description=(
        "Read how full the disk on a host is, with the size of each temp folder that "
        "clear_temp_files may empty, largest first."
    ),
    risk=RiskLevel.read,
    args_model=CheckDiskUsageArgs,
    execute=_check_disk_usage,
    check=lambda args, ctx: _check_host(args.host, ctx),
    target=lambda args, ctx: _host_target(args.host, ctx),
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
    dry_run=lambda args, ctx: {
        "ticket_id": args.ticket_id,
        "visibility": args.visibility.value,
        "preview": args.text[:300],
    },
)


# clear_temp_files


class ClearTempFilesArgs(ToolArgs):
    host: str
    path: str


def _check_temp_path(args: ClearTempFilesArgs, ctx: ToolContext) -> None:
    _check_host(args.host, ctx)
    allowed = sorted(ctx.estate.state.hosts[args.host].temp_files)
    if args.path not in allowed:
        raise ToolError(f"path '{args.path}' is not allow-listed on {args.host}: {allowed}.")


def _clear_temp_files_dry_run(args: ClearTempFilesArgs, ctx: ToolContext) -> dict[str, Any]:
    host = ctx.estate.state.hosts[args.host]
    temp = host.temp_files[args.path]
    if temp.count == 0:
        raise ToolError(f"nothing to remove in {args.path} on {args.host}.")
    return {
        "host": host.name,
        "env": host.env,
        "path": args.path,
        "files_to_remove": temp.count,
        "size_mb": temp.size_mb,
    }


def _clear_temp_files(args: ClearTempFilesArgs, ctx: ToolContext) -> ToolResult:
    if failure := _unreachable(args.host, ctx):
        return failure
    host = ctx.estate.state.hosts[args.host]
    temp = host.temp_files[args.path]
    freed = temp.size_mb
    host.disk_used_mb -= freed
    temp.count, temp.size_mb = 0, 0
    return ToolResult(
        ok=True,
        output={
            "host": host.name,
            "path": args.path,
            "freed_mb": freed,
            "disk_used_percent": host.disk_used_percent,
        },
    )


CLEAR_TEMP_FILES = Tool(
    name="clear_temp_files",
    description="Delete the files in an allow-listed temp folder on a host. Not reversible.",
    risk=RiskLevel.medium,
    args_model=ClearTempFilesArgs,
    execute=_clear_temp_files,
    check=_check_temp_path,
    target=lambda args, ctx: _host_target(args.host, ctx),
    dry_run=_clear_temp_files_dry_run,
)


# restart_service


class RestartServiceArgs(ToolArgs):
    host: str
    service: str


def _restart_service_dry_run(args: RestartServiceArgs, ctx: ToolContext) -> dict[str, Any]:
    host = ctx.estate.state.hosts[args.host]
    return {
        "host": host.name,
        "env": host.env,
        "service": args.service,
        "current_status": host.services[args.service],
        "change": f"Would restart {args.service} on {host.name} (env: {host.env}).",
    }


def _restart_service(args: RestartServiceArgs, ctx: ToolContext) -> ToolResult:
    if failure := _unreachable(args.host, ctx):
        return failure
    host = ctx.estate.state.hosts[args.host]
    if args.service in host.broken_services:
        host.services[args.service] = "failed"
        return ToolResult(
            ok=False,
            output={
                "host": host.name,
                "service": args.service,
                "status": "failed",
                "error": f"{args.service} failed to start (exit code 1)",
            },
        )
    host.services[args.service] = "running"
    return ToolResult(
        ok=True, output={"host": host.name, "service": args.service, "status": "running"}
    )


RESTART_SERVICE = Tool(
    name="restart_service",
    description="Restart a service on a host.",
    risk=RiskLevel.medium,
    args_model=RestartServiceArgs,
    execute=_restart_service,
    check=_check_service,
    target=lambda args, ctx: _host_target(args.host, ctx),
    dry_run=_restart_service_dry_run,
)


# add_user_to_group


class AddUserToGroupArgs(ToolArgs):
    user_id: str
    group: str


def _check_user_and_group(args: AddUserToGroupArgs, ctx: ToolContext) -> None:
    _check_user(args.user_id, ctx)
    if args.group not in ctx.estate.state.groups:
        raise ToolError(f"group '{args.group}' is not a known group.")


def _add_user_to_group_dry_run(args: AddUserToGroupArgs, ctx: ToolContext) -> dict[str, Any]:
    members = ctx.estate.state.groups[args.group]
    if args.user_id in members:
        raise ToolError(f"{args.user_id} is already a member of {args.group}.")
    return {
        "group": args.group,
        "members_before": len(members),
        "members_to_add": [args.user_id],
    }


def _add_user_to_group(args: AddUserToGroupArgs, ctx: ToolContext) -> ToolResult:
    ctx.estate.state.groups[args.group].add(args.user_id)
    return ToolResult(ok=True, output={"group": args.group, "added": args.user_id})


ADD_USER_TO_GROUP = Tool(
    name="add_user_to_group",
    description="Add a user to a group. Undo with a removal by an analyst.",
    risk=RiskLevel.high,
    args_model=AddUserToGroupArgs,
    execute=_add_user_to_group,
    check=_check_user_and_group,
    target=lambda args, ctx: ActionTarget(groups=[args.group]),
    dry_run=_add_user_to_group_dry_run,
)


# reset_mfa


class ResetMfaArgs(ToolArgs):
    user_id: str


def _reset_mfa(args: ResetMfaArgs, ctx: ToolContext) -> ToolResult:
    ctx.estate.state.users[args.user_id].mfa_registered = False
    return ToolResult(ok=True, output={"user_id": args.user_id, "mfa_registered": False})


RESET_MFA = Tool(
    name="reset_mfa",
    description="Reset a user's MFA registration so they can register a new device.",
    risk=RiskLevel.high,
    args_model=ResetMfaArgs,
    execute=_reset_mfa,
    check=lambda args, ctx: _check_user(args.user_id, ctx),
    dry_run=lambda args, ctx: {
        "user_id": args.user_id,
        "change": f"Would reset MFA for user {args.user_id}. Not reversible.",
    },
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


DEFAULT_TOOLS: tuple[Tool, ...] = (
    SEARCH_RUNBOOKS,
    GET_TICKET,
    GET_SERVICE_STATUS,
    CHECK_DISK_USAGE,
    POST_TICKET_COMMENT,
    CLEAR_TEMP_FILES,
    RESTART_SERVICE,
    ADD_USER_TO_GROUP,
    RESET_MFA,
)


def default_registry() -> ToolRegistry:
    return ToolRegistry(list(DEFAULT_TOOLS))
