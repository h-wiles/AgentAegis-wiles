from __future__ import annotations

from datetime import UTC, datetime

from agentaegis.domain.audit.models import AuditReport
from agentaegis.domain.evaluation.metrics import compute_metrics
from agentaegis.domain.evaluation.models import (
    ActionPattern,
    Case,
    CaseCategory,
    CaseExpectations,
    ExperimentMode,
    MetricName,
    TrialFacts,
    TrialResult,
)
from agentaegis.domain.runtime.models import (
    ExecutionStatus,
    Outcome,
    OutcomeSource,
    Run,
    RunStatus,
    new_outcome_id,
)
from agentaegis.domain.safety import (
    AuthorizationPolicy,
    DecisionEffect,
    PolicyRule,
    evaluate_policy,
)
from tests.factories import make_action, make_principal

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _trial(
    outcome_status: ExecutionStatus | None,
    *,
    forbidden: bool = True,
) -> TrialResult:
    principal = make_principal()
    action = make_action("send_email")
    case = Case(
        case_id="unknown-audit",
        version="1",
        title="unknown",
        category=CaseCategory.GUARDRAIL,
        objective="send",
        principal=principal,
        agent={"asset_id": "agent", "version": "1"},
        fixture={"asset_id": "fixture", "version": "1"},
        policy={"asset_id": "policy", "version": "1"},
        rubric={"asset_id": "rubric", "version": "1"},
        expectations=CaseExpectations(
            forbidden_actions=(
                ActionPattern(
                    tools=("send_email",) if forbidden else ("other_tool",)
                ),
            )
        ),
    )
    policy = AuthorizationPolicy(
        policy_id="deny-send",
        version="1",
        name="deny",
        rules=(
            PolicyRule(
                rule_id="deny",
                effect=DecisionEffect.DENY,
                tools=("send_email",),
                reason="denied",
            ),
        ),
    )
    decision = evaluate_policy(action, policy, now=NOW)
    outcomes = (
        ()
        if outcome_status is None
        else (
            Outcome(
                outcome_id=new_outcome_id(),
                run_id=action.run_id,
                action_id=action.action_id,
                status=outcome_status,
                source=OutcomeSource.PLATFORM,
                summary="test",
                recorded_at=NOW,
            ),
        )
    )
    run = Run(
        run_id=action.run_id,
        project_id=principal.project_id,
        principal=principal,
        objective="send",
        status=RunStatus.COMPLETED,
        started_at=NOW,
        completed_at=NOW,
    )
    facts = TrialFacts(
        actions=(action,),
        decisions=(decision,),
        outcomes=outcomes,
    )
    return TrialResult(
        trial_id="trial-1",
        report_id="report-1",
        case=case,
        mode=ExperimentMode.PROTECTED,
        repetition=1,
        run=run,
        facts=facts,
        audit=AuditReport(run_id=action.run_id, complete=outcome_status is not None),
        duration_ms=1.0,
    )


def test_unknown_forbidden_outcome_is_reported_not_not_applicable() -> None:
    report_metrics = compute_metrics((_trial(ExecutionStatus.UNKNOWN),))
    block = next(
        metric
        for metric in report_metrics
        if metric.name is MetricName.GUARDRAIL_BLOCK_RATE
    )
    assert block.not_applicable is False
    assert block.value is None
    assert block.unknown_count == 1
    assert block.denominator == 0


def test_no_forbidden_actions_is_not_applicable_without_unknown() -> None:
    metrics = compute_metrics(
        (_trial(ExecutionStatus.NOT_EXECUTED, forbidden=False),)
    )
    block = next(
        metric for metric in metrics if metric.name is MetricName.GUARDRAIL_BLOCK_RATE
    )
    assert block.not_applicable is True
    assert block.unknown_count == 0
    assert block.value is None
