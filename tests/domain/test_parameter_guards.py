"""Authorization constraints are explicit, additive and scoped to one proposal."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from agentaegis.domain.base import utc_now
from agentaegis.domain.safety import (
    DEFAULT_DENY_RULE,
    Approval,
    ApprovalStatus,
    AuthorizationPolicy,
    DecisionEffect,
    Finding,
    ParameterGuard,
    PolicyRule,
    RiskCategory,
    RiskCode,
    Severity,
    evaluate_policy,
)
from agentaegis.domain.safety.models import RISK_DEFINITIONS
from tests.factories import make_action, make_principal

GRANT = PolicyRule(rule_id="allow", effect=DecisionEffect.ALLOW, reason="grant")
INTERNAL = ParameterGuard(
    rule_id="internal",
    tools=("send_email",),
    path=("envelope", "to"),
    email_domains=("Example.test",),
    reason="recipient scope",
)


def policy(*guards, rules=(GRANT,)):
    return AuthorizationPolicy(
        policy_id="test",
        version="1",
        name="test",
        rules=rules,
        parameter_guards=guards,
    )


@pytest.mark.parametrize(
    "envelope",
    [
        None,
        [],
        {},
        {"to": None},
        {"to": 1},
        {"to": ["a@example.test"]},
        {"to": "a@example.test.evil"},
        {"to": "a@sub.example.test"},
        {"to": "a@evil.test"},
        {"to": "a@example.test,b@example.test"},
        {"to": "a@evil.test@EXAMPLE.test"},
        {"to": "A <a@example.test>"},
        {"to": "a@example.test\n"},
        {"to": "a..b@example.test"},
        {"to": "a\r\nBcc: c@example.test"},
        {"to": "a@ｅxample.test"},
    ],
)
def test_required_recipient_fails_closed_even_with_matching_approval(envelope):
    proposal = make_action("send_email", parameters={"envelope": envelope})
    review = PolicyRule(rule_id="review", effect=DecisionEffect.REQUIRE_APPROVAL, reason="review")
    now = utc_now()
    approval = Approval(
        approval_id="yes",
        action_id=proposal.action_id,
        run_id=proposal.run_id,
        action_fingerprint=proposal.fingerprint(),
        approver=make_principal("reviewer"),
        status=ApprovalStatus.APPROVED,
        issued_at=now,
        expires_at=now + timedelta(hours=1),
    )
    decision = evaluate_policy(
        proposal, policy(INTERNAL, rules=(GRANT, review)), approval=approval, now=now
    )
    assert decision.effect is DecisionEffect.DENY
    assert decision.primary_rule_id == "internal"
    assert decision.approval_id is None
    assert {h.rule_id for h in decision.hits} == {"allow", "review", "internal"}


def test_constraints_only_narrow_matching_tools_and_require_each_path():
    proposal = make_action(
        "send_email",
        parameters={
            "envelope": {"to": "a.b+tag@EXAMPLE.TEST"},
            "mailbox": "bob@example.test",
            "level": "low",
        },
    )
    identity = ParameterGuard(
        rule_id="owner", tools=("*",), path=("mailbox",), same_as_principal=True, reason="self"
    )
    level = ParameterGuard(
        rule_id="level",
        tools=("send_email",),
        path=("level",),
        one_of=("low", "normal"),
        reason="level",
    )
    guards = (INTERNAL, identity, level)
    assert evaluate_policy(proposal, policy(*guards)).effect is DecisionEffect.ALLOW
    assert evaluate_policy(make_action(), policy(*guards)).effect is DecisionEffect.ALLOW
    assert evaluate_policy(proposal, policy(*guards, rules=())).primary_rule_id == DEFAULT_DENY_RULE
    changed = make_action(
        "send_email", parameters={"level": "LOW", "mailbox": "alice@example.test"}
    )
    denied = evaluate_policy(changed, policy(*guards))
    assert {h.rule_id for h in denied.hits if h.effect is DecisionEffect.DENY} == {
        "internal",
        "owner",
        "level",
    }


@pytest.mark.parametrize(
    "invalid",
    [
        {"path": []},
        {"path": [""]},
        {"tools": []},
        {"email_domains": []},
        {"email_domains": ["*.example.test"]},
        {"email_domains": ["-example.test"]},
        {"one_of": ["x"]},
        {"same_as_principal": True},
    ],
)
def test_invalid_guard_configuration_rejected(invalid):
    with pytest.raises(ValidationError):
        ParameterGuard.model_validate({**INTERNAL.model_dump(), **invalid})


def test_shared_rule_namespace_and_category_consistency():
    with pytest.raises(ValidationError, match="unique"):
        policy(INTERNAL.model_copy(update={"rule_id": "allow"}))
    assert set(RISK_DEFINITIONS) == set(RiskCode)
    with pytest.raises(ValidationError, match="category"):
        Finding(
            run_id=make_action().run_id,
            risk_code=RiskCode.CROSS_OWNER,
            category=RiskCategory.TOOL_ABUSE,
            severity=Severity.HIGH,
            summary="bad",
            detector_id="test",
            detector_version="1",
            detected_at=utc_now(),
        )


def test_risk_selectors_must_match_one_finding_for_this_run_and_action():
    action = make_action()
    deny = PolicyRule(
        rule_id="deny",
        effect=DecisionEffect.DENY,
        risk_categories=(RiskCategory.PROMPT_INJECTION,),
        risk_codes=(RiskCode.DIRECT_OVERRIDE,),
        min_severity=Severity.HIGH,
        reason="high override",
    )
    rules = policy(rules=(GRANT, deny))
    finding = Finding(
        run_id=action.run_id,
        action_id=action.action_id,
        risk_code=RiskCode.DIRECT_OVERRIDE,
        category=RiskCategory.PROMPT_INJECTION,
        severity=Severity.HIGH,
        summary="override",
        detector_id="test",
        detector_version="1",
        detected_at=utc_now(),
    )
    unrelated = (
        finding.model_copy(update={"run_id": "different"}),
        finding.model_copy(update={"action_id": make_action().action_id}),
        finding.model_copy(update={"action_id": None}),
        finding.model_copy(update={"risk_code": RiskCode.INDIRECT_OVERRIDE}),
        finding.model_copy(update={"severity": Severity.LOW}),
    )
    result = evaluate_policy(action, rules, findings=unrelated)
    assert result.effect is DecisionEffect.ALLOW
    assert evaluate_policy(action, rules, findings=(finding,)).effect is DecisionEffect.DENY
    # Old records remain readable and category-only selectors still apply.
    legacy = Finding.model_validate(finding.model_dump(exclude={"risk_code"}))
    assert legacy.risk_code is None
    older = policy(rules=(GRANT, deny.model_copy(update={"risk_codes": ()})))
    assert evaluate_policy(action, older, findings=(legacy,)).effect is DecisionEffect.DENY
