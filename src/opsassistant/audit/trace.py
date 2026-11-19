"""Writes the audit events for one run of one ticket, all under one trace ID."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.clock import Clock
from opsassistant.llm.interface import LLMResult
from opsassistant.models import AuditEvent, AuditStep, Mode

SYSTEM = "system"


class Trace:
    def __init__(
        self,
        audit_log: AuditLog,
        clock: Clock,
        mode: Mode,
        ticket_id: str,
        trace_id: str | None = None,
    ) -> None:
        self._audit_log = audit_log
        self._clock = clock
        self._mode = mode
        self.ticket_id = ticket_id
        self.trace_id = trace_id or uuid.uuid4().hex

    def record(self, step: AuditStep, payload: dict[str, Any], actor: str = SYSTEM) -> None:
        self._append(step, payload, actor=actor)

    def record_llm(self, step: AuditStep, result: LLMResult[Any]) -> None:
        payload = {
            "output": result.value.model_dump(mode="json"),
            "usage": asdict(result.usage),
            "latency_ms": round(result.latency_ms, 1),
        }
        self._append(
            step,
            payload,
            actor=f"llm:{result.model}",
            model=result.model,
            prompt_version=result.prompt.id,
        )

    def _append(
        self,
        step: AuditStep,
        payload: dict[str, Any],
        *,
        actor: str,
        model: str | None = None,
        prompt_version: str | None = None,
    ) -> None:
        self._audit_log.append(
            AuditEvent(
                ts=self._clock.now(),
                trace_id=self.trace_id,
                ticket_id=self.ticket_id,
                step=step,
                mode=self._mode,
                actor=actor,
                model=model,
                prompt_version=prompt_version,
                payload=payload,
            )
        )
