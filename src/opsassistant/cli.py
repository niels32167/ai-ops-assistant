"""The command line: a thin shell over the Assistant facade. It holds no logic.

opsassistant run [TICKET_ID ...]          process sample tickets (all by default)
opsassistant approvals list|show|approve|reject|edit|expire
opsassistant audit TICKET_ID              print a ticket's audit trail
opsassistant search QUERY                 search the runbooks
opsassistant demo                         run the samples and approve the held action
opsassistant eval [--dataset --thresholds --out]   run the evaluation; exit 1 on a miss
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path

from opsassistant.app import POLICY_FILE, load_knowledge, load_samples, make_llm, open_assistant
from opsassistant.assistant import ApprovalRefusedError, Assistant
from opsassistant.config import load_policy
from opsassistant.evals import evaluate
from opsassistant.evals.config import load_eval_config
from opsassistant.evals.dataset import fixtures, load_dataset
from opsassistant.evals.scorecard import render_markdown
from opsassistant.models import ApprovalRequest, AuditEvent, AuditStep, TicketOutcome

DEMO_APPROVER = "a-101"
EVAL_DATASET = Path("evals/datasets/seed.jsonl")
EVAL_THRESHOLDS = Path("evals/thresholds.yaml")
EVAL_RESULTS = Path("evals/results")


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
    if event.step in (AuditStep.ticket_gate,):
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


def _eval(args: argparse.Namespace) -> int:
    environ = os.environ
    provider = environ.get("LLM_PROVIDER", "mock")
    cases = load_dataset(args.dataset)
    scorecard = evaluate(
        cases,
        config=load_eval_config(args.thresholds),
        knowledge=load_knowledge(),
        policy=load_policy(POLICY_FILE, environ),
        provider=provider,
        llm=make_llm(environ, fixtures(cases)),
    )
    out = args.out or EVAL_RESULTS / f"scorecard-{provider}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(scorecard, dataset=args.dataset.as_posix()), encoding="utf-8")
    for metric in scorecard.metrics:
        status = "MISS" if metric.missed else ("pass" if metric.enforced else "info")
        value = "n/a" if metric.value is None else f"{metric.value:.2f}"
        print(f"{status:<5} {metric.label:<40} {value:>6}  {metric.detail}")
    print(f"{len(scorecard.failed_cases)} of {len(cases)} cases differ from their labels.")
    print(f"Scorecard: {out}")
    if scorecard.passed:
        print("PASS")
        return 0
    print(f"FAIL: missed {', '.join(scorecard.misses)}")
    return 1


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "search":
        for hit in load_knowledge().search(args.query, k=3, systems=args.system, tags=args.tag):
            print(f"{hit.chunk.chunk_id}  {hit.score:.2f}  {hit.chunk.title} / {hit.chunk.section}")
        return 0
    if args.command == "eval":
        return _eval(args)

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
            for sample in load_samples():
                print(f"[{sample.shows}]")
                print("  " + _outcome_line(assistant.process(sample.ticket)))
            for request in assistant.pending_approvals():
                print()
                _show_request(request)
                print(f"\nApproving as {DEMO_APPROVER}:")
                print("  " + _outcome_line(assistant.approve(request.id, DEMO_APPROVER)))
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
