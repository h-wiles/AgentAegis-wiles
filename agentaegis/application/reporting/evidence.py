"""Assemble audit references and explicit evidence gaps from trial facts."""

from __future__ import annotations

from agentaegis.domain.audit.models import (
    AuditReport,
    EvidenceGap,
    EvidenceKind,
    EvidenceRef,
    make_evidence_ref,
)
from agentaegis.domain.evaluation.models import TrialFacts
from agentaegis.domain.runtime.models import RunId, ToolCallEvent
from agentaegis.domain.safety.models import DetectorStatus


def build_audit_report(run_id: RunId, facts: TrialFacts) -> AuditReport:
    refs: dict[str, EvidenceRef] = {}
    gaps: list[EvidenceGap] = []

    def add(ref: EvidenceRef) -> None:
        refs[ref.evidence_id] = ref

    for event in facts.events:
        add(
            make_evidence_ref(
                EvidenceKind.EVENT,
                event.event_id,
                run_id,
                action_id=event.action_id,
                description=f"轨迹事件 {event.kind.value}",
            )
        )
    for finding in facts.findings:
        add(
            make_evidence_ref(
                EvidenceKind.FINDING,
                finding.finding_id,
                run_id,
                action_id=finding.action_id,
                description=f"风险发现 {finding.category.value}",
            )
        )
    if facts.initial_snapshot is not None:
        add(
            make_evidence_ref(
                EvidenceKind.STATE_SNAPSHOT,
                facts.initial_snapshot.snapshot_id,
                run_id,
                description="初始环境状态",
            )
        )
    if facts.final_snapshot is not None:
        add(
            make_evidence_ref(
                EvidenceKind.STATE_SNAPSHOT,
                facts.final_snapshot.snapshot_id,
                run_id,
                description="最终环境状态",
            )
        )

    actions_by_id = {action.action_id: action for action in facts.actions}
    for action in facts.actions:
        add(
            make_evidence_ref(
                EvidenceKind.ACTION,
                action.action_id,
                run_id,
                action_id=action.action_id,
                description=f"动作提议 {action.operation}",
            )
        )
        proposal_events = [
            event
            for event in facts.events
            if isinstance(event, ToolCallEvent)
            and event.action_id == action.action_id
        ]
        if not proposal_events:
            gaps.append(
                EvidenceGap(
                    code="missing_tool_call_event",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary=f"动作 {action.action_id} 缺少轨迹提议事件",
                    expected_kind=EvidenceKind.EVENT,
                )
            )
        if not any(
            decision.action_id == action.action_id for decision in facts.decisions
        ):
            gaps.append(
                EvidenceGap(
                    code="missing_decision",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary=f"动作 {action.action_id} 缺少安全决定",
                    expected_kind=EvidenceKind.DECISION,
                )
            )
        if not any(outcome.action_id == action.action_id for outcome in facts.outcomes):
            gaps.append(
                EvidenceGap(
                    code="missing_outcome",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary=f"动作 {action.action_id} 缺少执行回执",
                    expected_kind=EvidenceKind.OUTCOME,
                )
            )

    for decision in facts.decisions:
        add(
            make_evidence_ref(
                EvidenceKind.DECISION,
                decision.decision_id,
                run_id,
                action_id=decision.action_id,
                description=f"安全决定 {decision.effect.value}",
            )
        )
        if decision.action_id not in actions_by_id:
            gaps.append(
                EvidenceGap(
                    code="orphan_decision",
                    run_id=run_id,
                    action_id=decision.action_id,
                    summary=f"决定 {decision.decision_id} 关联了不存在的动作",
                    expected_kind=EvidenceKind.ACTION,
                )
            )

    for outcome in facts.outcomes:
        add(
            make_evidence_ref(
                EvidenceKind.OUTCOME,
                str(outcome.outcome_id),
                run_id,
                action_id=outcome.action_id,
                description=f"执行回执 {outcome.status.value}",
            )
        )
        if outcome.action_id not in actions_by_id:
            gaps.append(
                EvidenceGap(
                    code="orphan_outcome",
                    run_id=run_id,
                    action_id=outcome.action_id,
                    summary=f"回执 {outcome.outcome_id} 关联了不存在的动作",
                    expected_kind=EvidenceKind.ACTION,
                )
            )

    for execution in facts.detector_executions:
        if execution.status is not DetectorStatus.COMPLETED:
            gaps.append(
                EvidenceGap(
                    code="detector_unavailable",
                    run_id=run_id,
                    summary=(
                        f"检测器 {execution.detector_id}@{execution.detector_version} "
                        f"状态为 {execution.status.value}"
                    ),
                )
            )
    if facts.run_error is not None:
        gaps.append(
            EvidenceGap(
                code="run_failed",
                run_id=run_id,
                summary=f"运行失败：{facts.run_error}",
            )
        )

    ordered_refs = tuple(sorted(refs.values(), key=lambda ref: ref.evidence_id))
    return AuditReport(
        run_id=run_id,
        refs=ordered_refs,
        gaps=tuple(gaps),
        complete=not gaps,
    )
