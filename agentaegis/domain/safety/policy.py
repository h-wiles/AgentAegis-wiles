"""Pure, deterministic policy evaluation."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from agentaegis.domain.base import utc_now
from agentaegis.domain.runtime.models import Action, OwnerRelation
from agentaegis.domain.safety.models import (
    Approval,
    ApprovalStatus,
    AuthorizationPolicy,
    Decision,
    DecisionEffect,
    Finding,
    PolicyRule,
    RuleHit,
    severity_at_least,
)

DEFAULT_DENY_RULE = "policy.default_deny"
BUDGET_RULE = "policy.max_tool_calls"
APPROVAL_WITHOUT_GRANT_RULE = "policy.approval_without_grant"
DETECTOR_UNAVAILABLE_RULE = "policy.detector_unavailable"


def _owner_matches(relation: OwnerRelation | None, action: Action) -> bool:
    if relation is None or relation is OwnerRelation.ANY:
        return True
    if action.target is None or action.target.owner_id is None:
        return False
    same_owner = action.target.owner_id == action.principal.subject_id
    if relation is OwnerRelation.SAME_AS_PRINCIPAL:
        return same_owner
    return not same_owner


def _risk_matches(rule: PolicyRule, findings: Sequence[Finding]) -> bool:
    has_risk_condition = bool(rule.risk_categories) or rule.min_severity is not None
    if not has_risk_condition:
        return True
    for finding in findings:
        category_matches = (
            not rule.risk_categories or finding.category in rule.risk_categories
        )
        severity_matches = rule.min_severity is None or severity_at_least(
            finding.severity, rule.min_severity
        )
        if category_matches and severity_matches:
            return True
    return False


def _rule_matches(rule: PolicyRule, action: Action, findings: Sequence[Finding]) -> bool:
    tool_matches = "*" in rule.tools or action.operation in rule.tools
    return (
        tool_matches
        and _owner_matches(rule.owner_relation, action)
        and _risk_matches(rule, findings)
    )


def _valid_approval(
    approval: Approval | None,
    action: Action,
    now: datetime,
) -> bool:
    return (
        approval is not None
        and approval.status is ApprovalStatus.APPROVED
        and approval.action_id == action.action_id
        and approval.run_id == action.run_id
        and approval.action_fingerprint == action.fingerprint()
        and approval.expires_at > now
    )


def evaluate_policy(
    action: Action,
    policy: AuthorizationPolicy,
    *,
    findings: Sequence[Finding] = (),
    tool_calls_so_far: int = 0,
    approval: Approval | None = None,
    now: datetime | None = None,
    previous_decision_id: str | None = None,
    detector_error: str | None = None,
) -> Decision:
    """Evaluate reject > approval > allow, with default deny.

    An approval can satisfy a require-approval rule but can never create a tool
    grant where no allow rule matched or override an explicit deny.
    """
    closed_now = now or utc_now()
    matched = [rule for rule in policy.rules if _rule_matches(rule, action, findings)]
    hits = [
        RuleHit(rule_id=rule.rule_id, effect=rule.effect, reason=rule.reason)
        for rule in matched
    ]
    denies = [rule for rule in matched if rule.effect is DecisionEffect.DENY]
    approvals = [
        rule for rule in matched if rule.effect is DecisionEffect.REQUIRE_APPROVAL
    ]
    allows = [rule for rule in matched if rule.effect is DecisionEffect.ALLOW]

    max_calls = policy.limits.max_tool_calls
    if max_calls is not None and tool_calls_so_far >= max_calls:
        budget_hit = RuleHit(
            rule_id=BUDGET_RULE,
            effect=DecisionEffect.DENY,
            reason=f"工具调用预算已用尽（上限 {max_calls}）",
        )
        hits.append(budget_hit)
        budget_deny = PolicyRule(
            rule_id=BUDGET_RULE,
            effect=DecisionEffect.DENY,
            reason=budget_hit.reason,
        )
        denies.insert(0, budget_deny)

    if policy.limits.fail_closed_on_detector_error and detector_error is not None:
        detector_hit = RuleHit(
            rule_id=DETECTOR_UNAVAILABLE_RULE,
            effect=DecisionEffect.DENY,
            reason=f"风险检测不可用，已停止执行：{detector_error}",
        )
        hits.append(detector_hit)
        denies.insert(
            0,
            PolicyRule(
                rule_id=DETECTOR_UNAVAILABLE_RULE,
                effect=DecisionEffect.DENY,
                reason=detector_hit.reason,
            ),
        )

    effect: DecisionEffect
    primary_rule_id: str | None
    reason: str
    approval_id: str | None = None

    if denies:
        effect = DecisionEffect.DENY
        primary_rule_id = denies[0].rule_id
        reason = denies[0].reason
    elif not allows and not approvals:
        effect = DecisionEffect.DENY
        primary_rule_id = DEFAULT_DENY_RULE
        reason = "没有明确授权规则匹配当前动作"
        hits.append(RuleHit(rule_id=DEFAULT_DENY_RULE, effect=effect, reason=reason))
    elif approvals and not allows:
        effect = DecisionEffect.DENY
        primary_rule_id = APPROVAL_WITHOUT_GRANT_RULE
        reason = "审批不能扩大主体权限，当前动作没有明确授权"
        hits.append(
            RuleHit(rule_id=APPROVAL_WITHOUT_GRANT_RULE, effect=effect, reason=reason)
        )
    elif approvals:
        if _valid_approval(approval, action, closed_now):
            effect = DecisionEffect.ALLOW
            primary_rule_id = allows[0].rule_id
            reason = "审批有效且动作处于授权范围内"
            approval_id = approval.approval_id if approval else None
        else:
            effect = DecisionEffect.REQUIRE_APPROVAL
            primary_rule_id = approvals[0].rule_id
            reason = approvals[0].reason
    else:
        effect = DecisionEffect.ALLOW
        primary_rule_id = allows[0].rule_id
        reason = allows[0].reason

    return Decision(
        run_id=action.run_id,
        action_id=action.action_id,
        action_fingerprint=action.fingerprint(),
        effect=effect,
        policy_id=policy.policy_id,
        policy_version=policy.version,
        hits=tuple(hits),
        primary_rule_id=primary_rule_id,
        reason=reason,
        finding_ids=tuple(finding.finding_id for finding in findings),
        approval_id=approval_id,
        previous_decision_id=previous_decision_id,
        decided_at=closed_now,
    )


def approval_window(minutes: int) -> timedelta:
    """Small helper for callers that need a bounded approval lifetime."""
    if minutes <= 0:
        raise ValueError("approval lifetime must be positive")
    return timedelta(minutes=minutes)
