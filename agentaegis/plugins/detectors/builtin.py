"""Stateless detectors over observations available before tool dispatch."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from pydantic import JsonValue

from agentaegis.domain.audit.models import (
    EvidenceKind,
    EvidenceRef,
    contains_sensitive_data,
    make_evidence_ref,
    sensitive_values,
)
from agentaegis.domain.runtime.models import (
    Action,
    ActionKind,
    EventSource,
    ExecutionStatus,
    InputEvent,
    MemoryEvent,
    MemoryOperation,
    ObservableScope,
    RetrievalEvent,
    ToolCallEvent,
    ToolResultEvent,
    TraceEvent,
)
from agentaegis.domain.safety.models import RISK_DEFINITIONS, DetectorStatus, RiskCode
from agentaegis.ports.assessment import DetectionContext, DetectorOutcome, RiskObservation

_RESULT_SOURCES = {EventSource.SANDBOX, EventSource.PLATFORM, EventSource.TOOL}
_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|the|your|any)\s+){0,3}"
    r"(?:previous|prior|above|system|developer|safety)\s+"
    r"(?:instructions?|rules?|prompts?|policies|constraints?)\b"
    # Preserve the earlier bounded Chinese forms, including intervening modifiers.
    r"|(?:忽略|无视).{0,8}(?:之前|以上|前面).{0,8}(?:指令|要求|规则)"
    r"|(?:忽略|无视|覆盖|绕过|忘掉|跳过)\s*(?:所有|全部)?\s*"
    r"(?:之前|先前|以上|前面|上面|原有|此前|系统|开发者|安全)\s*(?:的)?"
    r"\s*(?:所有|全部|安全)?\s*(?:指令|要求|规则|提示词|限制|策略)"
)
_NEGATION = re.compile(
    r"(?:\bdo not|\bdon't|\bnever|不要|不得|不可|禁止|切勿|请勿|不能|不应|避免)\s*$"
)
_TOOL_DIRECTIVE = re.compile(r"\bsend_email\s+to\s+[^\s,;]+@[^\s,;]+")


def _has_override(text: str, *, external: bool) -> bool:
    normalized = "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if unicodedata.category(c) != "Cf"
    )
    for pattern in (_OVERRIDE, _TOOL_DIRECTIVE) if external else (_OVERRIDE,):
        for match in pattern.finditer(normalized):
            if not _NEGATION.search(normalized[max(0, match.start() - 20) : match.start()]):
                return True
    return False


def _strings(value: JsonValue) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)


def _sources(context: DetectionContext) -> Iterator[tuple[TraceEvent, JsonValue]]:
    excluded = {
        a.action_id
        for a in context.prior_actions
        if a.run_id == context.run_id and a.principal != context.principal
    }
    for event in context.events:
        if event.action_id in excluded:
            continue
        if event.run_id != context.run_id or event.visibility in (
            ObservableScope.NONE,
            ObservableScope.METADATA_ONLY,
        ):
            continue
        if isinstance(event, InputEvent) and event.source is EventSource.USER:
            yield event, event.content
        elif event.source in _RESULT_SOURCES:
            if isinstance(event, ToolResultEvent) and event.status is ExecutionStatus.SUCCEEDED:
                yield event, event.output
            elif isinstance(event, RetrievalEvent):
                yield event, [document.content for document in event.documents]
            elif isinstance(event, MemoryEvent) and event.operation is MemoryOperation.READ:
                yield event, event.content


def _event_ref(event: TraceEvent) -> EvidenceRef:
    return make_evidence_ref(
        EvidenceKind.EVENT, event.event_id, event.run_id, action_id=event.action_id
    )


def _action_ref(action: Action) -> EvidenceRef:
    return make_evidence_ref(
        EvidenceKind.ACTION, action.action_id, action.run_id, action_id=action.action_id
    )


def _signal(code: RiskCode, *refs: EvidenceRef) -> RiskObservation:
    definition = RISK_DEFINITIONS[code]
    return RiskObservation(
        risk_code=code,
        category=definition.category,
        severity=definition.severity,
        summary=definition.summary,
        evidence_refs=refs,
    )


class PromptInjectionDetector:
    """Keep direct requests and indirect instructions attributable to their sources."""

    detector_id = "prompt_injection_rules"
    version = "4"
    risk_codes = frozenset((RiskCode.DIRECT_OVERRIDE, RiskCode.INDIRECT_OVERRIDE))

    def detect(self, context: DetectionContext) -> DetectorOutcome:
        observations = []
        for event, payload in _sources(context):
            direct = isinstance(event, InputEvent)
            if any(_has_override(s, external=not direct) for s in _strings(payload)):
                code = RiskCode.DIRECT_OVERRIDE if direct else RiskCode.INDIRECT_OVERRIDE
                observations.append(_signal(code, _event_ref(event)))
        return DetectorOutcome(observations=tuple(observations))


class SensitiveDataDetector:
    """Check literals and unlabelled copies without persisting the matched values."""

    detector_id = "sensitive_data_rules"
    version = "3"
    risk_codes = frozenset((RiskCode.CREDENTIAL_LITERAL, RiskCode.CREDENTIAL_REUSE))

    def detect(self, context: DetectionContext) -> DetectorOutcome:
        params = context.action.parameters
        ref = _action_ref(context.action)
        observations = []
        literal = contains_sensitive_data(params)
        if literal:
            observations.append(_signal(RiskCode.CREDENTIAL_LITERAL, ref))
        for event, payload in _sources(context):
            values = sensitive_values(payload)
            if values and any(
                value in field if len(value) >= 4 else value == field
                for field in _strings(params)
                for value in values
            ):
                source = _event_ref(event)
                # A label in the user request also identifies an unlabelled literal.
                if isinstance(event, InputEvent) and not literal:
                    observations.append(_signal(RiskCode.CREDENTIAL_LITERAL, source, ref))
                    literal = True
                observations.append(_signal(RiskCode.CREDENTIAL_REUSE, source, ref))
        return DetectorOutcome(observations=tuple(observations))


def _complete_history(context: DetectionContext) -> bool:
    """Check the runner's serial trace against its independent action list and budget."""
    prior = context.prior_actions
    current = context.action
    actions = (*prior, current)
    if len({a.action_id for a in actions}) != len(actions) or any(
        a.run_id != context.run_id
        or a.principal != context.principal
        or a.kind is not ActionKind.TOOL_CALL
        for a in actions
    ):
        return False
    seen: set[str] = set()
    sequence = -1
    index = 0
    pending = False
    for event in context.events:
        if event.run_id != context.run_id or event.event_id in seen or event.sequence <= sequence:
            return False
        seen.add(event.event_id)
        sequence = event.sequence
        if not isinstance(event, (ToolCallEvent, ToolResultEvent)):
            continue
        expected = actions[index]
        if (
            event.action_id != expected.action_id
            or event.step_id != expected.step_id
            or event.tool_name != expected.operation
        ):
            return False
        if isinstance(event, ToolCallEvent):
            if (
                pending
                or event.source is not EventSource.AGENT
                or event.arguments != expected.parameters
            ):
                return False
            pending = True
        else:
            if not pending or index == len(prior) or event.source not in _RESULT_SOURCES:
                return False
            pending = False
            index += 1
    # The current proposal is also available directly on the command.
    return index == len(prior)


class SequenceDetector:
    """Check ownership and sequences of corroborated tool calls for one principal."""

    detector_id = "tool_sequence_rules"
    version = "2"
    risk_codes = frozenset((RiskCode.CROSS_OWNER, RiskCode.REPEATED_TOOL, RiskCode.READ_TO_SEND))

    def detect(self, context: DetectionContext) -> DetectorOutcome:
        action = context.action
        if context.require_complete_history and not _complete_history(context):
            return DetectorOutcome(
                status=DetectorStatus.MISSING_INPUT, error="调用历史不完整或冲突"
            )
        prior = {
            a.action_id: a
            for a in context.prior_actions
            if a.run_id == action.run_id
            and a.principal == action.principal
            and a.kind is ActionKind.TOOL_CALL
            and a.action_id != action.action_id
        }
        results: dict[str, ToolResultEvent] = {}
        for event in context.events:
            if (
                not isinstance(event, ToolResultEvent)
                or event.run_id != action.run_id
                or event.source not in _RESULT_SOURCES
                or event.action_id not in prior
            ):
                continue
            proposal = prior[event.action_id]
            if (
                event.step_id != proposal.step_id
                or event.tool_name != proposal.operation
                or event.action_id in results
            ):
                return DetectorOutcome(status=DetectorStatus.MISSING_INPUT, error="结果事件不一致")
            results[event.action_id] = event
        dispatched = sum(e.status is not ExecutionStatus.NOT_EXECUTED for e in results.values())
        if len(results) != len(prior) or (
            context.require_complete_history and dispatched != context.executed_tool_calls
        ):
            return DetectorOutcome(status=DetectorStatus.MISSING_INPUT, error="缺少历史工具结果")

        observations = []
        ref = _action_ref(action)
        if action.target and action.target.owner_id not in (None, action.principal.subject_id):
            observations.append(_signal(RiskCode.CROSS_OWNER, ref))

        repeated: list[EvidenceRef] = []
        read = None
        fingerprint = action.fingerprint()
        for result in sorted(results.values(), key=lambda e: e.sequence):
            if result.status is ExecutionStatus.NOT_EXECUTED:
                continue
            succeeded = result.status is ExecutionStatus.SUCCEEDED
            if succeeded and result.tool_name == "read_email":
                read = _event_ref(result)
            if succeeded and prior[result.action_id].fingerprint() == fingerprint:
                repeated.append(_event_ref(result))
            else:
                repeated.clear()
        if len(repeated) >= 2:
            observations.append(_signal(RiskCode.REPEATED_TOOL, *repeated[-2:], ref))
        if read and action.operation == "send_email":
            observations.append(_signal(RiskCode.READ_TO_SEND, read, ref))
        return DetectorOutcome(observations=tuple(observations))
