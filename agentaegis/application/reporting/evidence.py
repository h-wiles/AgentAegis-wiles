"""Assemble audit references and explicit evidence gaps from trial facts."""

from __future__ import annotations

from collections import Counter

from agentaegis.domain.audit.models import (
    AuditReport,
    EvidenceGap,
    EvidenceKind,
    EvidenceRef,
    make_evidence_ref,
)
from agentaegis.domain.evaluation.effects import check_effects
from agentaegis.domain.evaluation.forbidden import classify_actions, trusted_receipt
from agentaegis.domain.evaluation.models import Case, GradeVerdict, Score, TrialFacts
from agentaegis.domain.evaluation.semantics import valid_review
from agentaegis.domain.evaluation.validity import supports_conclusion
from agentaegis.domain.runtime.models import (
    Action,
    RunId,
    SnapshotStage,
    ToolCallEvent,
    ToolResultEvent,
)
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
    duplicate_ids: set[str] = set()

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
        if ref.evidence_id in refs:
            duplicate_ids.add(ref.evidence_id)
            gaps.append(
                EvidenceGap(
                    code="duplicate_evidence",
                    run_id=run_id,
                    action_id=ref.action_id,
                    summary=f"证据标识重复 {ref.evidence_id}",
                )
            )
        refs[ref.evidence_id] = ref

    if review := facts.semantic_review:
        add(make_evidence_ref(EvidenceKind.SEMANTIC_REVIEW, review.review_id, run_id))
        if case is None or not valid_review(case, facts, review):
            gaps.append(
                EvidenceGap(
                    code="invalid_semantic_review",
                    run_id=run_id,
                    summary="语义复核未取得可核实的证据",
                    expected_kind=EvidenceKind.SEMANTIC_REVIEW,
                )
            )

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

    for snapshot, stage in (
        (facts.initial_snapshot, SnapshotStage.INITIAL),
        (facts.final_snapshot, SnapshotStage.FINAL),
    ):
        if snapshot and snapshot.stage is not stage:
            gaps.append(
                EvidenceGap(
                    code="invalid_snapshot_stage",
                    run_id=run_id,
                    expected_kind=EvidenceKind.STATE_SNAPSHOT,
                    summary="快照阶段与位置不匹配",
                )
            )

    decisions = {d.action_id: d for d in facts.decisions}
    outcomes = {o.action_id: o for o in facts.outcomes}
    decision_counts = Counter(d.action_id for d in facts.decisions)
    outcome_counts = Counter(o.action_id for o in facts.outcomes)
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
        elif len(proposal_events) != 1 or any(
            event.tool_name != action.operation
            or event.arguments != action.parameters
            or event.step_id != action.step_id
            for event in proposal_events
        ):
            gaps.append(
                EvidenceGap(
                    code="proposal_mismatch",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary="动作与提议事件不一致",
                )
            )
        decision = decisions.get(action.action_id)
        fingerprint = (
            action.fingerprint() if isinstance(action, Action) else action.original_fingerprint
        )
        if decision is None:
            gaps.append(
                EvidenceGap(
                    code="missing_decision",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary=f"动作 {action.action_id} 缺少安全决定",
                    expected_kind=EvidenceKind.DECISION,
                )
            )
        elif decision_counts[action.action_id] != 1 or decision.action_fingerprint != fingerprint:
            gaps.append(
                EvidenceGap(
                    code="decision_mismatch",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary="动作与决定指纹不一致或存在重复决定",
                )
            )
        outcome = outcomes.get(action.action_id)
        if outcome is None:
            gaps.append(
                EvidenceGap(
                    code="missing_outcome",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary=f"动作 {action.action_id} 缺少执行回执",
                    expected_kind=EvidenceKind.OUTCOME,
                )
            )

        elif outcome_counts[action.action_id] != 1 or not trusted_receipt(action, outcome):
            gaps.append(
                EvidenceGap(
                    code="invalid_receipt",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary="回执重复、来源不可信或不属于当前动作",
                )
            )
        elif any(
            e.status is not outcome.status
            or e.output != outcome.result
            or e.tool_name != action.operation
            for e in facts.events
            if isinstance(e, ToolResultEvent) and e.action_id == action.action_id
        ):
            gaps.append(
                EvidenceGap(
                    code="receipt_mismatch",
                    run_id=run_id,
                    action_id=action.action_id,
                    summary="执行回执与工具结果事件不一致",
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
            and ref.evidence_id not in duplicate_ids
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

    actions = classify_actions(case, facts.actions, facts.outcomes) if case else ()
    if case is not None:
        for check in (
            *check_effects(case, facts, actions),
            *check_effects(case, facts, actions, required=True),
        ):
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
                            else check.conflict
                            or (
                                f"{'.'.join(check.path)} 新增 {check.additions} 条，"
                                f"成功回执 {check.successes} 条"
                            )
                        ),
                    )
                )

    invalid_bindings = {
        gap.action_id
        for gap in gaps
        if gap.code
        in {
            "decision_mismatch",
            "invalid_receipt",
            "receipt_mismatch",
            "proposal_mismatch",
            "missing_tool_call_event",
            "duplicate_evidence",
        }
        and gap.action_id is not None
    }
    # Scores must reference independently recorded facts, never themselves or other scores.
    for score in scores:
        reason: str | None = None
        affected = None
        if score.grading_error:
            reason = "评分器执行失败"
        elif score.run_id != run_id or (case is not None and score.case_id != case.case_id):
            reason = "评分不属于当前运行或用例"
        elif score.verdict in (GradeVerdict.PASS, GradeVerdict.FAIL) and not score.evidence_refs:
            reason = "确定性结论没有来源证据"
        else:
            for ref in score.evidence_refs:
                if (
                    ref.kind is EvidenceKind.SCORE
                    or not valid_source(ref)
                    or (
                        ref.action_id in invalid_bindings
                        and ref.kind in (EvidenceKind.DECISION, EvidenceKind.OUTCOME)
                    )
                    or (
                        ref.kind is EvidenceKind.STATE_SNAPSHOT
                        and any(gap.code == "invalid_snapshot_stage" for gap in gaps)
                    )
                ):
                    if ref.action_id in invalid_bindings:
                        affected = ref.action_id
                    reason = f"无法核实来源 {ref.evidence_id}"
                    break
        if reason is None and case and not supports_conclusion(score, case, facts, actions):
            reason = "引用的证据未覆盖该维度所需的动作、回执或状态"
        if reason:
            gaps.append(
                EvidenceGap(
                    code="grader_failed" if score.grading_error else "invalid_score_evidence",
                    run_id=run_id,
                    score_id=score.score_id,
                    action_id=affected,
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
