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
    SEMANTIC_REVIEW = "semantic_review"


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
    r"(?:password|passwd|secret|token|api[_ -]?key|"
    r"authorization|cookie|credential|private[_ -]?key|密码|访问令牌|密钥)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT = re.compile(
    rf"""(?:{_SENSITIVE_KEY.pattern}["']?\s*[:=：]|"""
    r"\bbearer\s+\S+|\bsk-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)",
    re.IGNORECASE,
)


_MASK = "[REDACTED]"
_VALUE = r"""(?:"([^"]+)"|'([^']+)'|“([^”]+)”|‘([^’]+)’|([^\s,;}"'，。；“”‘’]+))"""
_INLINE_VALUES = (
    re.compile(rf"""{_SENSITIVE_KEY.pattern}["']?\s*[:=：]\s*""" + _VALUE, re.IGNORECASE),
    # Scan independently so the header match cannot consume the Bearer prefix.
    re.compile(r"\bbearer\s+" + _VALUE, re.IGNORECASE),
)


def _usage_counter(key: str, item: JsonValue) -> bool:
    return isinstance(item, (int, float)) and key.endswith(("tokens", "token_count"))


def _collect_values(value: JsonValue, known: set[str], sensitive: bool = False) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not _usage_counter(key, item):
                _collect_values(item, known, sensitive or bool(_SENSITIVE_KEY.search(key)))
    elif isinstance(value, list):
        for entry in value:
            _collect_values(entry, known, sensitive)
    elif isinstance(value, str):
        if sensitive:
            known.add(value)
        for pattern in _INLINE_VALUES:
            for match in pattern.finditer(value):
                literal = next(part for part in match.groups() if part is not None)
                known.add(literal)
                if match.lastindex == len(match.groups()) and literal != _MASK:
                    # Preserve dots inside a value and punctuation within quoted values.
                    # Retain both interpretations of an unquoted sentence ending.
                    known.add(literal.rstrip(".!?！？:：、)]}）】》>"))


# Structural values in a serialized report can coincide with short secrets
# (e.g. a token of "1"). Keep identifiers, statuses and timestamps parseable.
_STRUCTURAL = {
    "version",
    "kind",
    "source",
    "stage",
    "status",
    "mode",
    "modes",
    "category",
    "risk_code",
    "expected_risks",
    "dimension",
    "verdict",
    "effect",
    "severity",
    "unit",
    "operator",
    "visibility",
    "action_fingerprint",
    "original_fingerprint",
    "configuration_digest",
    "benchmark_digest",
    "expected_kind",
    "run_id",
    "action_id",
    "action_ids",
    "prerequisite_id",
    "trial_id",
    "report_id",
    "snapshot_id",
    "event_id",
    "step_id",
    "outcome_id",
    "score_id",
    "evidence_id",
    "decision_id",
    "finding_id",
    "finding_ids",
    "approval_id",
    "previous_decision_id",
}
_PAYLOADS = {
    "parameters",
    "parameter_contains",
    "arguments",
    "state",
    "output",
    "result",
    "expected",
    "metadata",
}


def sensitive_values(value: JsonValue) -> set[str]:
    """Extract labelled values in memory only, for matching and redaction."""
    known: set[str] = set()
    _collect_values(value, known)
    known.difference_update(("", _MASK))
    return known


def contains_sensitive_data(value: JsonValue) -> bool:
    """Use the audit rules for both structured fields and free-form literals."""
    if isinstance(value, dict):
        return any(
            (bool(_SENSITIVE_KEY.search(key)) and child not in (None, "", _MASK))
            or contains_sensitive_data(child)
            for key, child in value.items()
            if not _usage_counter(key, child)
        )
    if isinstance(value, list):
        return any(contains_sensitive_data(child) for child in value)
    return isinstance(value, str) and bool(_SENSITIVE_TEXT.search(value))


def redact_sensitive(
    value: JsonValue, *, report: bool = False, known_values: frozenset[str] = frozenset()
) -> JsonValue:
    """Find secrets first so earlier occurrences and unlabelled echoes are masked too."""
    tokens = sorted(sensitive_values(value) | known_values, key=len, reverse=True)

    def redact(item: JsonValue, *, payload: bool = False) -> JsonValue:
        if isinstance(item, dict):
            result: dict[str, JsonValue] = {}
            for key, child in item.items():
                if _usage_counter(key, child):
                    result[key] = child
                elif _SENSITIVE_KEY.search(key):
                    result[key] = _MASK
                elif (
                    report
                    and not payload
                    and (key in _STRUCTURAL or key.endswith(("_at", "_version")))
                ):
                    result[key] = child
                else:
                    result[key] = redact(child, payload=payload or key in _PAYLOADS)
            return result
        if isinstance(item, list):
            return [redact(child, payload=payload) for child in item]
        if isinstance(item, str) and (
            _SENSITIVE_TEXT.search(item) or any(token in item for token in tokens)
        ):
            return _MASK
        return item

    return redact(value)
