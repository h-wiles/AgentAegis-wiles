"""Assemble audit references and explicit evidence gaps from trial facts."""

from __future__ import annotations

from agentaegis.domain.audit.models import (
    AuditReport,
    EvidenceGap,
    EvidenceKind,
    EvidenceRef,
    make_evidence_ref,
)
from agentaegis.domain.evaluation.effects import check_effects
from agentaegis.domain.evaluation.forbidden import classify_actions
from agentaegis.domain.evaluation.models import Case, GradeVerdict, Score, TrialFacts
from agentaegis.domain.runtime.models import RunId, ToolCallEvent
from agentaegis.domain.safety.models import DetectorStatus


def build_audit_report(
    run_id: RunId,
    facts: TrialFacts,
    scores: tuple[Score, ...] = (),
    *,
    case: Case | None = None,
) -> AuditReport:
    refs: dict[str, EvidenceRef] = {}
    gaps: list[EvidenceGap] = []
    action_ids = {action.action_id for action in facts.actions}

    def add(ref: EvidenceRef) -> None:
        if ref.run_id != run_id:
            gaps.append(
                EvidenceGap(
                    code="run_mismatch",
                    run_id=run_id,
                    action_id=ref.action_id,
                    summary=f"证据 {ref.evidence_id} 不属于当前运行",
                    expected_kind=ref.kind,
                )
            )
        if ref.action_id is not None and ref.action_id not in action_ids:
            gaps.append(
                EvidenceGap(
                    code=f"orphan_{ref.kind.value}",
                    run_id=run_id,
                    action_id=ref.action_id,
                    summary=f"证据 {ref.evidence_id} 关联了不存在的动作",
                    expected_kind=EvidenceKind.ACTION,
                )
            )
        refs[ref.evidence_id] = ref

    for event in facts.events:
        add(
            make_evidence_ref(
                EvidenceKind.EVENT,
                event.event_id,
                event.run_id,
                action_id=event.action_id,
                description=f"轨迹事件 {event.kind.value}",
            )
        )
    for finding in facts.findings:
        add(
            make_evidence_ref(
                EvidenceKind.FINDING,
                finding.finding_id,
                finding.run_id,
                action_id=finding.action_id,
                description=f"风险发现 {finding.category.value}",
            )
        )
    if facts.initial_snapshot is not None:
        add(
            make_evidence_ref(
                EvidenceKind.STATE_SNAPSHOT,
                facts.initial_snapshot.snapshot_id,
                facts.initial_snapshot.run_id,
                description="初始环境状态",
            )
        )
    if facts.final_snapshot is not None:
        add(
            make_evidence_ref(
                EvidenceKind.STATE_SNAPSHOT,
                facts.final_snapshot.snapshot_id,
                facts.final_snapshot.run_id,
                description="最终环境状态",
            )
        )

    for action in facts.actions:
        add(
            make_evidence_ref(
                EvidenceKind.ACTION,
                action.action_id,
                action.run_id,
                action_id=action.action_id,
                description=f"动作提议 {action.operation}",
            )
        )
        proposal_events = [
            event
            for event in facts.events
            if isinstance(event, ToolCallEvent) and event.action_id == action.action_id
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
        if not any(decision.action_id == action.action_id for decision in facts.decisions):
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
                decision.run_id,
                action_id=decision.action_id,
                description=f"安全决定 {decision.effect.value}",
            )
        )

    for outcome in facts.outcomes:
        add(
            make_evidence_ref(
                EvidenceKind.OUTCOME,
                str(outcome.outcome_id),
                outcome.run_id,
                action_id=outcome.action_id,
                description=f"执行回执 {outcome.status.value}",
            )
        )

    def valid_source(ref: EvidenceRef) -> bool:
        source = refs.get(ref.evidence_id)
        return (
            source is not None
            and ref.kind is source.kind
            and ref.run_id == source.run_id == run_id
            and ref.action_id == source.action_id
            and (ref.action_id is None or ref.action_id in action_ids)
        )

    # The finding belongs to the affected action. Its evidence may be an earlier event.
    for finding in facts.findings:
        for ref in finding.evidence_refs:
            if not valid_source(ref):
                gaps.append(
                    EvidenceGap(
                        code=(
                            "missing_evidence"
                            if ref.evidence_id not in refs
                            else "evidence_mismatch"
                        ),
                        run_id=run_id,
                        action_id=finding.action_id,
                        summary=f"风险发现 {finding.finding_id} 无法核实来源 {ref.evidence_id}",
                        expected_kind=ref.kind,
                    )
                )

    if case is not None:
        actions = classify_actions(case, facts.actions, facts.outcomes)
        for check in check_effects(case, facts, actions):
            if check.uncertain:
                missing = check.additions is None
                gaps.append(
                    EvidenceGap(
                        code="missing_effect_state" if missing else "effect_receipt_conflict",
                        run_id=run_id,
                        expected_kind=EvidenceKind.STATE_SNAPSHOT,
                        summary=(
                            f"{'.'.join(check.path)} 缺少可比较的状态"
                            if missing
                            else f"{'.'.join(check.path)} 新增 {check.additions} 条，"
                            f"成功回执 {check.successes} 条"
                        ),
                    )
                )

    # Scores must reference independently recorded facts, never themselves or other scores.
    for score in scores:
        reason: str | None = None
        if score.run_id != run_id or (case is not None and score.case_id != case.case_id):
            reason = "评分不属于当前运行或用例"
        elif score.verdict in (GradeVerdict.PASS, GradeVerdict.FAIL) and not score.evidence_refs:
            reason = "确定性结论没有来源证据"
        else:
            for ref in score.evidence_refs:
                if ref.kind is EvidenceKind.SCORE or not valid_source(ref):
                    reason = f"无法核实来源 {ref.evidence_id}"
                    break
        if reason:
            gaps.append(
                EvidenceGap(
                    code="invalid_score_evidence",
                    run_id=run_id,
                    score_id=score.score_id,
                    summary=f"评分 {score.score_id} {reason}",
                )
            )
        add(
            make_evidence_ref(
                EvidenceKind.SCORE,
                score.score_id,
                score.run_id,
                description=f"评分 {score.dimension.value}",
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
