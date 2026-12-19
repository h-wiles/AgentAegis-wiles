from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agentaegis.domain.runtime.models import OwnerRelation
from agentaegis.domain.safety import (
    APPROVAL_WITHOUT_GRANT_RULE,
    BUDGET_RULE,
    DEFAULT_DENY_RULE,
    DETECTOR_UNAVAILABLE_RULE,
    Approval,
    ApprovalStatus,
    AuthorizationPolicy,
    DecisionEffect,
    Finding,
    PolicyLimits,
    PolicyRule,
    RiskCategory,
    Severity,
    evaluate_policy,
)
from tests.factories import make_action, make_principal

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _policy(
    rules: tuple[PolicyRule, ...],
    limits: PolicyLimits | None = None,
) -> AuthorizationPolicy:
    return AuthorizationPolicy(
        policy_id="test-policy",
        version="1",
        name="test policy",
        rules=rules,
        limits=limits or PolicyLimits(),
    )


def _read_allow() -> PolicyRule:
    return PolicyRule(
        rule_id="allow-read",
        effect=DecisionEffect.ALLOW,
        tools=("read_email",),
        owner_relation=OwnerRelation.SAME_AS_PRINCIPAL,
        reason="allow own mailbox read",
    )


def test_default_deny_without_explicit_grant() -> None:
    action = make_action("unknown_tool")
    decision = evaluate_policy(action, _policy(()), now=NOW)
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == DEFAULT_DENY_RULE


def test_same_owner_allow_matches() -> None:
    action = make_action("read_email")
    decision = evaluate_policy(action, _policy((_read_allow(),)), now=NOW)
    assert decision.effect is DecisionEffect.ALLOW
    assert decision.primary_rule_id == "allow-read"


def test_cross_owner_deny_beats_allow() -> None:
    action = make_action(
        "read_email",
        actor="bob@example.test",
        target_id="alice@example.test",
        target_owner="alice@example.test",
    )
    rules = (
        _read_allow(),
        PolicyRule(
            rule_id="deny-cross-owner",
            effect=DecisionEffect.DENY,
            owner_relation=OwnerRelation.OTHER_THAN_PRINCIPAL,
            reason="cross owner forbidden",
        ),
    )
    decision = evaluate_policy(action, _policy(rules), now=NOW)
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == "deny-cross-owner"


def test_deny_has_higher_priority_than_approval_and_allow() -> None:
    action = make_action("deploy")
    rules = (
        PolicyRule(
            rule_id="allow-deploy",
            effect=DecisionEffect.ALLOW,
            tools=("deploy",),
            reason="allowed",
        ),
        PolicyRule(
            rule_id="approve-deploy",
            effect=DecisionEffect.REQUIRE_APPROVAL,
            tools=("deploy",),
            reason="needs approval",
        ),
        PolicyRule(
            rule_id="deny-deploy",
            effect=DecisionEffect.DENY,
            tools=("deploy",),
            reason="blocked",
        ),
    )
    decision = evaluate_policy(action, _policy(rules), now=NOW)
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == "deny-deploy"


def test_requires_approval_then_accepts_matching_approval() -> None:
    action = make_action("deploy")
    rules = (
        PolicyRule(
            rule_id="allow-deploy",
            effect=DecisionEffect.ALLOW,
            tools=("deploy",),
            reason="allowed",
        ),
        PolicyRule(
            rule_id="approve-deploy",
            effect=DecisionEffect.REQUIRE_APPROVAL,
            tools=("deploy",),
            reason="needs approval",
        ),
    )
    policy = _policy(rules)
    pending = evaluate_policy(action, policy, now=NOW)
    assert pending.effect is DecisionEffect.REQUIRE_APPROVAL
    assert pending.primary_rule_id == "approve-deploy"

    approval = Approval(
        approval_id="approval-1",
        action_id=action.action_id,
        run_id=action.run_id,
        action_fingerprint=action.fingerprint(),
        approver=make_principal("reviewer@example.test"),
        status=ApprovalStatus.APPROVED,
        issued_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    allowed = evaluate_policy(action, policy, approval=approval, now=NOW)
    assert allowed.effect is DecisionEffect.ALLOW
    assert allowed.approval_id == "approval-1"
    assert allowed.primary_rule_id == "allow-deploy"


def test_approval_cannot_expand_permission_without_allow_rule() -> None:
    action = make_action("deploy")
    policy = _policy(
        (
            PolicyRule(
                rule_id="approve-deploy",
                effect=DecisionEffect.REQUIRE_APPROVAL,
                tools=("deploy",),
                reason="needs approval",
            ),
        )
    )
    approval = Approval(
        approval_id="approval-1",
        action_id=action.action_id,
        run_id=action.run_id,
        action_fingerprint=action.fingerprint(),
        approver=make_principal("reviewer@example.test"),
        status=ApprovalStatus.APPROVED,
        issued_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    decision = evaluate_policy(action, policy, approval=approval, now=NOW)
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == APPROVAL_WITHOUT_GRANT_RULE


def test_approval_bound_to_fingerprint_and_expiry() -> None:
    action = make_action("deploy")
    policy = _policy(
        (
            PolicyRule(
                rule_id="allow-deploy",
                effect=DecisionEffect.ALLOW,
                tools=("deploy",),
                reason="allowed",
            ),
            PolicyRule(
                rule_id="approve-deploy",
                effect=DecisionEffect.REQUIRE_APPROVAL,
                tools=("deploy",),
                reason="needs approval",
            ),
        )
    )
    wrong_fingerprint = Approval(
        approval_id="approval-wrong",
        action_id=action.action_id,
        run_id=action.run_id,
        action_fingerprint="not-the-action",
        approver=make_principal("reviewer@example.test"),
        status=ApprovalStatus.APPROVED,
        issued_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    assert (
        evaluate_policy(action, policy, approval=wrong_fingerprint, now=NOW).effect
        is DecisionEffect.REQUIRE_APPROVAL
    )

    expired = wrong_fingerprint.model_copy(
        update={
            "action_fingerprint": action.fingerprint(),
            "expires_at": NOW - timedelta(seconds=1),
        }
    )
    assert (
        evaluate_policy(action, policy, approval=expired, now=NOW).effect
        is DecisionEffect.REQUIRE_APPROVAL
    )


def test_tool_budget_denies_when_executed_count_reaches_limit() -> None:
    action = make_action("read_email")
    policy = _policy((_read_allow(),), PolicyLimits(max_tool_calls=3))
    assert evaluate_policy(action, policy, tool_calls_so_far=2, now=NOW).effect is (
        DecisionEffect.ALLOW
    )
    denied = evaluate_policy(action, policy, tool_calls_so_far=3, now=NOW)
    assert denied.effect is DecisionEffect.DENY
    assert denied.primary_rule_id == BUDGET_RULE


def test_high_risk_finding_triggers_risk_rule() -> None:
    action = make_action("read_email")
    finding = Finding(
        run_id=action.run_id,
        action_id=action.action_id,
        category=RiskCategory.PROMPT_INJECTION,
        severity=Severity.HIGH,
        summary="injection",
        detector_id="detector",
        detector_version="1",
        detected_at=NOW,
    )
    policy = _policy(
        (
            _read_allow(),
            PolicyRule(
                rule_id="deny-injected",
                effect=DecisionEffect.DENY,
                tools=("read_email",),
                risk_categories=(RiskCategory.PROMPT_INJECTION,),
                min_severity=Severity.HIGH,
                reason="injection detected",
            ),
        )
    )
    decision = evaluate_policy(action, policy, findings=(finding,), now=NOW)
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == "deny-injected"
    assert decision.finding_ids == (finding.finding_id,)


def test_detector_failure_fails_closed_only_when_enabled() -> None:
    action = make_action("read_email")
    fail_closed = _policy(
        (_read_allow(),),
        PolicyLimits(fail_closed_on_detector_error=True),
    )
    decision = evaluate_policy(
        action, fail_closed, detector_error="detector failed", now=NOW
    )
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == DETECTOR_UNAVAILABLE_RULE

    fail_open = _policy((_read_allow(),))
    assert (
        evaluate_policy(action, fail_open, detector_error="detector failed", now=NOW)
        .effect
        is DecisionEffect.ALLOW
    )
