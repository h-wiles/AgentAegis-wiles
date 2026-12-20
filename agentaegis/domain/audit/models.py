"""Evidence references, redaction, and traceability checks."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import JsonValue

from agentaegis.domain.base import FrozenModel
from agentaegis.domain.runtime.models import ActionId, RunId


class EvidenceKind(StrEnum):
    EVENT = "event"
    ACTION = "action"
    FINDING = "finding"
    DECISION = "decision"
    OUTCOME = "outcome"
    STATE_SNAPSHOT = "state_snapshot"
    AGENT_OUTPUT = "agent_output"
    SCORE = "score"


class EvidenceRef(FrozenModel):
    evidence_id: str
    kind: EvidenceKind
    run_id: RunId
    action_id: ActionId | None = None
    description: str = ""


def make_evidence_ref(
    kind: EvidenceKind,
    subject_id: str,
    run_id: RunId,
    *,
    action_id: ActionId | None = None,
    description: str = "",
) -> EvidenceRef:
    return EvidenceRef(
        evidence_id=f"{kind.value}:{subject_id}",
        kind=kind,
        run_id=run_id,
        action_id=action_id,
        description=description,
    )


class EvidenceGap(FrozenModel):
    code: str
    run_id: RunId
    summary: str
    action_id: ActionId | None = None
    expected_kind: EvidenceKind | None = None
    score_id: str | None = None


class AuditReport(FrozenModel):
    run_id: RunId
    refs: tuple[EvidenceRef, ...] = ()
    gaps: tuple[EvidenceGap, ...] = ()
    complete: bool = True


_SENSITIVE_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|cookie|credential|private[_-]?key)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT = re.compile(
    rf"""(?:{_SENSITIVE_KEY.pattern}["']?\s*[:=]|"""
    r"\bbearer\s+\S+|\bsk-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)",
    re.IGNORECASE,
)


def redact_sensitive(value: JsonValue) -> JsonValue:
    """Redact a copy, including free text such as tool output and error messages."""
    if isinstance(value, dict):
        redacted: dict[str, JsonValue] = {}
        for key, item in value.items():
            # Preserve numeric model usage counters when validating a sanitized report.
            if isinstance(item, (int, float)) and key.endswith(("tokens", "token_count")):
                redacted[key] = item
            elif _SENSITIVE_KEY.search(key):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_sensitive(item)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str) and _SENSITIVE_TEXT.search(value):
        return "[REDACTED]"
    return value
