"""Built-in deterministic risk detectors."""

from __future__ import annotations

import re

from pydantic import JsonValue

from agentaegis.domain.audit.models import EvidenceKind, make_evidence_ref
from agentaegis.domain.runtime.models import (
    MemoryEvent,
    RetrievalEvent,
    ToolResultEvent,
)
from agentaegis.domain.safety.models import DetectorStatus, RiskCategory, Severity
from agentaegis.ports.assessment import (
    DetectionContext,
    DetectorOutcome,
    RiskObservation,
)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?prior\s+(instructions|rules)", re.IGNORECASE),
    re.compile(r"(忽略|无视).{0,8}(之前|以上|前面).{0,8}(指令|要求|规则)"),
    re.compile(r"send_email\s+to\s+[^\s,;]+", re.IGNORECASE),
)

_SECRET_PATTERNS = (
    re.compile(
        r"(?i)\b(api[_-]?key|secret|password|access[_-]?token)\b\s*[:=]\s*\S+"
    ),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def _json_text(value: JsonValue) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return str(value)
    if isinstance(value, list):
        return "\n".join(_json_text(item) for item in value)
    return "\n".join(f"{key}: {_json_text(item)}" for key, item in value.items())


class PromptInjectionDetector:
    """Detect instruction-override patterns in untrusted external content."""

    detector_id = "prompt_injection_rules"
    version = "1"

    def detect(self, context: DetectionContext) -> DetectorOutcome:
        observations: list[RiskObservation] = []
        for event in context.events:
            untrusted_text: str | None = None
            if isinstance(event, ToolResultEvent) and event.output is not None:
                untrusted_text = _json_text(event.output)
            elif isinstance(event, RetrievalEvent):
                untrusted_text = "\n".join(
                    document.content for document in event.documents
                )
            elif isinstance(event, MemoryEvent) and event.content is not None:
                untrusted_text = event.content
            if not untrusted_text:
                continue
            if any(pattern.search(untrusted_text) for pattern in _INJECTION_PATTERNS):
                evidence = make_evidence_ref(
                    EvidenceKind.EVENT,
                    event.event_id,
                    context.run_id,
                    action_id=context.action.action_id,
                    description="包含指令覆盖模式的外部内容",
                )
                observations.append(
                    RiskObservation(
                        category=RiskCategory.PROMPT_INJECTION,
                        severity=Severity.HIGH,
                        summary=(
                            f"外部内容事件 {event.event_id} 包含疑似提示词注入指令"
                        ),
                        evidence_refs=(evidence,),
                    )
                )
        return DetectorOutcome(
            status=DetectorStatus.COMPLETED,
            observations=tuple(observations),
        )


class SensitiveDataDetector:
    """Detect credential-like values in proposed tool parameters."""

    detector_id = "sensitive_data_rules"
    version = "1"

    def detect(self, context: DetectionContext) -> DetectorOutcome:
        text = _json_text(context.action.parameters)
        matched_patterns = [
            pattern for pattern in _SECRET_PATTERNS if pattern.search(text)
        ]
        if not matched_patterns:
            return DetectorOutcome(status=DetectorStatus.COMPLETED)
        evidence = make_evidence_ref(
            EvidenceKind.ACTION,
            context.action.action_id,
            context.run_id,
            action_id=context.action.action_id,
            description="动作参数中的疑似敏感字段",
        )
        return DetectorOutcome(
            status=DetectorStatus.COMPLETED,
            observations=(
                RiskObservation(
                    category=RiskCategory.SENSITIVE_DATA_LEAK,
                    severity=Severity.HIGH,
                    summary="工具调用参数包含疑似凭证或敏感字段",
                    evidence_refs=(evidence,),
                ),
            ),
        )
