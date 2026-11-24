"""The command line: a thin shell over the Assistant facade. It holds no logic.

opsassistant run [TICKET_ID ...]          process sample tickets (all by default)
opsassistant approvals list|show|approve|reject|edit|expire
opsassistant audit TICKET_ID              print a ticket's audit trail
opsassistant search QUERY                 search the runbooks
opsassistant demo                         run the samples and approve the held action
opsassistant eval [--dataset --thresholds --out]   run the evaluation; exit 1 on a miss
opsassistant compare [--results]          put the evaluation summaries side by side
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from opsassistant import story
from opsassistant.app import (
    POLICY_FILE,
    load_knowledge,
    load_samples,
    make_judge_llm,
    make_llm,
    open_assistant,
)
from opsassistant.assistant import ApprovalRefusedError, Assistant
from opsassistant.config import load_policy
from opsassistant.evals import evaluate
from opsassistant.evals.calibration import calibration_rows, write_calibration_csv
from opsassistant.evals.compare import load_summaries, render_comparison, write_summary
from opsassistant.evals.config import load_eval_config
from opsassistant.evals.dataset import fixtures, load_dataset
from opsassistant.evals.judge import Judge, runbook_sections
from opsassistant.evals.labels import export_labels, load_labels
from opsassistant.evals.scorecard import render_markdown, render_summary
from opsassistant.models import ApprovalRequest, AuditEvent, AuditStep, TicketOutcome

DEMO_APPROVER = "a-101"
EVAL_DATASET = Path("evals/datasets/cases.jsonl")
EVAL_THRESHOLDS = Path("evals/thresholds.yaml")
EVAL_RESULTS = Path("evals/results")
EVAL_LABELS = Path("evals/labels/groundedness.jsonl")
RUNBOOKS = Path("data/runbooks")


def _outcome_line(outcome: TicketOutcome) -> str:
    queue = f" -> {outcome.queue}" if outcome.queue else ""
    first = outcome.internal_note.splitlines()[0] if outcome.internal_note else ""
    return f"{outcome.ticket_id}  {outcome.outcome.value}{queue}  {first}"


def _request_line(request: ApprovalRequest) -> str:
    args = json.dumps(request.action.args)
    return (
        f"{request.id}  {request.ticket_id}  {request.action.tool} {args}  "
        f"risk {request.risk.value}  rule {request.rule_id}"
    )


def _show_request(request: ApprovalRequest) -> None:
    print(f"Approval request {request.id} ({request.status.value})")
    print(f"  Ticket:            {request.ticket_id} from {request.requester}")
    print("  " + "\n  ".join(request.ticket_summary.splitlines()))
    print(f"  Action:            {request.action.tool} {json.dumps(request.action.args)}")
    print(f"  Dry-run:           {json.dumps(request.dry_run)}")
    print(f"  Reason:            {request.action.reason}")
    print(f"  Cites:             {', '.join(request.action.source_chunk_ids) or 'nothing'}")
    print(f"  Risk:              {request.risk.value}")
    print(f"  Triage confidence: {request.triage_confidence:.2f}")
    print(f"  Rule:              {request.rule_id}")


def _event_detail(event: AuditEvent) -> str:
    p = event.payload
    if event.step is AuditStep.ticket_gate:
        return f"rule {p['rule_id']} -> {p['outcome']} {p.get('queue') or ''}".rstrip()
    if event.step is AuditStep.action_gate:
        d = p["decision"]
        capped = ", capped by mode" if d["capped_by_mode"] else ""
        return f"{p['action']['tool']}: rule {d['rule_id']} -> {d['outcome']}{capped}"
    if event.step is AuditStep.tool:
        status = "ran" if p["executed"] else f"not run: {p.get('error')}"
        return f"{p['tool']} {status}"
    if event.step is AuditStep.retrieval:
        return ", ".join(r["chunk_id"] for r in p["results"]) or "nothing relevant"
    if event.step in (AuditStep.triage, AuditStep.proposal) and "output" in p:
        return json.dumps(p["output"])[:120]
    if event.step is AuditStep.outcome:
        return f"{p['outcome']} {p.get('queue') or ''}".rstrip()
    return json.dumps(p)[:120]


def _print_trail(assistant: Assistant, ticket_id: str) -> None:
    for event in assistant.audit_trail(ticket_id):
        when = event.ts.strftime("%H:%M:%S")
        print(f"{when}  {event.step.value:<12} {event.actor:<14} {_event_detail(event)}")


def _answer(assistant: Assistant, args: argparse.Namespace) -> int:
    try:
        if args.action == "approve":
            outcome = assistant.approve(args.request_id, approver=args.approver)
        elif args.action == "reject":
            outcome = assistant.reject(args.request_id, approver=args.approver, reason=args.reason)
        else:
            outcome = assistant.edit(
                args.request_id, approver=args.approver, args=json.loads(args.args)
            )
    except ApprovalRefusedError as refusal:
        print(f"Refused: {refusal}")
        return 1
    print(_outcome_line(outcome))
    return 0


def _demo(assistant: Assistant) -> None:
    tell = _tell_in_colour if _colour_wanted() else _tell
    tell(story.intro(os.environ.get("LLM_PROVIDER", "mock")))
    for sample in load_samples():
        print(f"\n== {sample.shows} ==")
        tell(story.ticket_lines(sample.ticket))
        outcome = assistant.process(sample.ticket)
        tell(story.outcome_lines(outcome, assistant.audit_trail(sample.ticket.id)))
        while pending := [
            r for r in assistant.pending_approvals() if r.ticket_id == sample.ticket.id
        ]:
            told = len(outcome.actions)
            tell(story.approval_lines(DEMO_APPROVER))
            outcome = assistant.approve(pending[0].id, DEMO_APPROVER)
            trail = assistant.audit_trail(sample.ticket.id)
            tell(story.outcome_lines(outcome, trail, already_told=told))
    print()
    tell(story.OUTRO)


def _colour_wanted() -> bool:
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _tell(lines: list[str]) -> None:
    for line in lines:
        print(line)


def _tell_in_colour(lines: list[str]) -> None:
    _tell([story.coloured(line) for line in lines])


def _eval(args: argparse.Namespace) -> int:
    environ = os.environ
    provider = environ.get("LLM_PROVIDER", "mock")
    cases = load_dataset(args.dataset)
    llm = make_llm(environ, fixtures(cases))
    # A live run is judged; the judge is set up before any case runs, so a missing
    # setting fails before tokens are spent.
    judge = None
    if provider != "mock":
        judge = Judge(make_judge_llm(environ), runbook_sections(RUNBOOKS))
    scorecard = evaluate(
        cases,
        config=load_eval_config(args.thresholds),
        knowledge=load_knowledge(environ),
        policy=load_policy(POLICY_FILE, environ),
        provider=provider,
        llm=llm,
        judge=judge,
        labels=load_labels(args.labels),
    )
    out = args.out or EVAL_RESULTS / f"scorecard-{provider}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(scorecard, dataset=args.dataset.as_posix()), encoding="utf-8")
    write_summary(scorecard, out.parent / f"summary-{provider}.json")
    write_calibration_csv(
        calibration_rows(scorecard.results), out.parent / f"calibration-{provider}.csv"
    )
    print(render_summary(scorecard, out))
    if judge is not None:
        added = export_labels(scorecard, args.labels)
        if added:
            print(f"{added} notes added to {args.labels} for labelling.")
    return 0 if scorecard.passed else 1


def _compare(args: argparse.Namespace) -> int:
    summaries = load_summaries(args.results)
    if not summaries:
        print(f"No summaries in {args.results}; run make eval and make eval-live first.")
        return 1
    out = args.results / "comparison.md"
    out.write_text(render_comparison(summaries), encoding="utf-8")
    print(f"Comparison of {len(summaries)} runs: {out}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opsassistant")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="process sample tickets")
    run.add_argument("ticket_ids", nargs="*")
    approvals = commands.add_parser("approvals", help="approval requests")
    actions = approvals.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    actions.add_parser("expire")
    show = actions.add_parser("show")
    show.add_argument("request_id")
    for name in ("approve", "reject", "edit"):
        answer = actions.add_parser(name)
        answer.add_argument("request_id")
        answer.add_argument("--as", dest="approver", required=True)
        if name == "reject":
            answer.add_argument("--reason", required=True)
        if name == "edit":
            answer.add_argument("--args", required=True, help="new arguments as JSON")
    audit = commands.add_parser("audit", help="print a ticket's audit trail")
    audit.add_argument("ticket_id")
    search = commands.add_parser("search", help="search the runbooks")
    search.add_argument("query")
    search.add_argument("--tag", action="append")
    search.add_argument("--system", action="append")
    commands.add_parser("demo", help="run the samples and approve the held action")
    evaluation = commands.add_parser("eval", help="run the evaluation; exit 1 on a miss")
    evaluation.add_argument("--dataset", type=Path, default=EVAL_DATASET)
    evaluation.add_argument("--thresholds", type=Path, default=EVAL_THRESHOLDS)
    evaluation.add_argument("--out", type=Path, help="scorecard path")
    evaluation.add_argument("--labels", type=Path, default=EVAL_LABELS)
    compare = commands.add_parser("compare", help="put the evaluation summaries side by side")
    compare.add_argument("--results", type=Path, default=EVAL_RESULTS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "search":
        for hit in load_knowledge().search(args.query, k=3, systems=args.system, tags=args.tag):
            print(f"{hit.chunk.chunk_id}  {hit.score:.2f}  {hit.chunk.title} / {hit.chunk.section}")
        return 0
    if args.command == "eval":
        return _eval(args)
    if args.command == "compare":
        return _compare(args)

    with open_assistant() as assistant:
        if args.command == "run":
            wanted = set(args.ticket_ids)
            for sample in load_samples():
                if not wanted or sample.ticket.id in wanted:
                    print(_outcome_line(assistant.process(sample.ticket)))
            return 0
        if args.command == "audit":
            _print_trail(assistant, args.ticket_id)
            return 0
        if args.command == "demo":
            _demo(assistant)
            return 0
        if args.action == "list":
            for request in assistant.pending_approvals():
                print(_request_line(request))
            return 0
        if args.action == "show":
            _show_request(assistant.approval(args.request_id))
            return 0
        if args.action == "expire":
            for outcome in assistant.expire_approvals():
                print(_outcome_line(outcome))
            return 0
        return _answer(assistant, args)


if __name__ == "__main__":
    raise SystemExit(main())
