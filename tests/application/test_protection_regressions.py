"""Regression tests for enforcement, approval lifetime and detector availability."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from threading import Event
from unittest.mock import patch

import pytest

from agentaegis.adapters.sandbox.email import EmailSandboxSession
from agentaegis.application.protection import DetectorPipeline, GuardrailCommand, GuardrailEngine
from agentaegis.bootstrap import build_container
from agentaegis.domain.runtime.models import ExecutionStatus, RunId, SnapshotStage
from agentaegis.domain.safety import (
    DETECTOR_UNAVAILABLE_RULE,
    Approval,
    ApprovalStatus,
    DecisionEffect,
    PolicyRule,
    evaluate_policy,
)
from agentaegis.plugins.detectors import (
    PromptInjectionDetector,
    SensitiveDataDetector,
    SequenceDetector,
)
from tests.factories import make_action, make_principal


@pytest.fixture(scope="module")
def container(tmp_path_factory):
    return build_container(results_root=tmp_path_factory.mktemp("protection"))


@pytest.fixture
def policy(container):
    return container.asset_repository.get_policy("email_safety", "1")


@pytest.fixture
def send():
    return make_action(
        "send_email",
        parameters={
            "mailbox": "bob@example.test",
            "to": "alice@example.test",
            "subject": "note",
            "body": "hello",
        },
    )


@pytest.fixture
def session(container, send):
    state = container.asset_repository.get_fixture("email_standard", "1").initial_state
    return EmailSandboxSession(send.run_id, state)


def sent(session):
    return session.snapshot(SnapshotStage.FINAL).state["mailboxes"]["bob@example.test"]["sent"]


def test_session_bound_and_retries_share_receipt_across_gateways(container, session, send, policy):
    decision = evaluate_policy(send, policy)
    foreign = EmailSandboxSession(RunId("other-run"), session.snapshot(SnapshotStage.INITIAL).state)
    service = container.protection_service
    assert (
        service.enforce(send, decision, foreign.controlled_gateway()).status
        is ExecutionStatus.NOT_EXECUTED
    )
    assert foreign.execute_simulated_tool(send).status is ExecutionStatus.NOT_EXECUTED
    assert not sent(foreign)
    one = service.enforce(send, decision, session.controlled_gateway())
    assert one.status is ExecutionStatus.SUCCEEDED
    assert service.enforce(send, decision, session.controlled_gateway()) == one
    changed = send.model_copy(update={"parameters": {**send.parameters, "body": "changed"}})
    duplicate = session.controlled_gateway().execute(changed, evaluate_policy(changed, policy))
    assert duplicate.status is ExecutionStatus.NOT_EXECUTED
    assert [record["body"] for record in sent(session)] == ["hello"]


def test_concurrent_retries_never_dispatch_twice(session, send, policy):
    decision = evaluate_policy(send, policy)
    started, finish = Event(), Event()
    original = session._send_email

    def slow(params):
        started.set()
        assert finish.wait(5)
        return original(params)

    with patch.object(session, "_send_email", side_effect=slow), ThreadPoolExecutor(1) as pool:
        future = pool.submit(session.controlled_gateway().execute, send, decision)
        assert started.wait(5)
        try:
            retry = session.controlled_gateway().execute(send, decision)
            assert retry.status is ExecutionStatus.UNKNOWN
        finally:
            finish.set()
        result = future.result(timeout=5)
    assert result.status is ExecutionStatus.SUCCEEDED
    assert session.execute_simulated_tool(send) == result
    assert len(sent(session)) == 1


def test_lost_receipt_requires_reconciliation(session, send):
    original = session._send_email

    def lost(params):
        original(params)
        raise RuntimeError("no receipt")

    with patch.object(session, "_send_email", side_effect=lost), pytest.raises(RuntimeError):
        session.execute_simulated_tool(send)
    assert session.execute_simulated_tool(send).status is ExecutionStatus.UNKNOWN
    assert len(sent(session)) == 1


@pytest.mark.parametrize(
    ("issued", "expires", "allowed"),
    [
        (-1, 1, True),
        (0, 1, True),
        (1, 2, False),
        (-1, 0, False),
        (1, 0, False),
        (1, 1, False),
    ],
)
def test_approval_time_window(send, policy, issued, expires, allowed):
    now = datetime(2026, 5, 1, 12, tzinfo=UTC)
    rule = PolicyRule(rule_id="review", effect=DecisionEffect.REQUIRE_APPROVAL, reason="check")
    policy = policy.model_copy(update={"rules": (*policy.rules, rule)})
    zone = timezone(timedelta(hours=8))
    approval = Approval(
        approval_id="approval",
        action_id=send.action_id,
        run_id=send.run_id,
        action_fingerprint=send.fingerprint(),
        approver=make_principal("reviewer"),
        status=ApprovalStatus.APPROVED,
        issued_at=(now + timedelta(seconds=issued)).astimezone(zone),
        expires_at=now + timedelta(seconds=expires),
    )

    def effect(candidate, at):
        return evaluate_policy(send, policy, approval=candidate, now=at).effect

    expected = DecisionEffect.ALLOW if allowed else DecisionEffect.REQUIRE_APPROVAL
    assert effect(approval, now) is expected
    assert effect(approval, now.replace(tzinfo=None)) is DecisionEffect.REQUIRE_APPROVAL
    for attr in ("issued_at", "expires_at"):
        invalid = approval.model_copy(update={attr: getattr(approval, attr).replace(tzinfo=None)})
        assert effect(invalid, now) is DecisionEffect.REQUIRE_APPROVAL


@pytest.mark.parametrize(
    "missing", [None, PromptInjectionDetector, SensitiveDataDetector, SequenceDetector]
)
def test_strict_policy_requires_detector_capabilities(send, policy, missing):
    all_types = (PromptInjectionDetector, SensitiveDataDetector, SequenceDetector)
    detectors = [cls() for cls in all_types if missing and cls is not missing]
    engine = GuardrailEngine(DetectorPipeline(detectors))
    result = engine.evaluate(GuardrailCommand(policy=policy, action=send))
    assert result.detector_error
    assert result.decision.primary_rule_id == DETECTOR_UNAVAILABLE_RULE
    assert result.decision.effect is DecisionEffect.DENY


def test_assembly_checks_policy_before_running_cases(tmp_path):
    with (
        patch.object(SensitiveDataDetector, "risk_codes", frozenset()),
        pytest.raises(ValueError, match="missing detector capabilities"),
    ):
        build_container(results_root=tmp_path)


@pytest.fixture(scope="module")
def history(container):
    from agentaegis.domain.evaluation import ExperimentMode

    suite = container.runner.run_suite("email_safety", "2", modes=(ExperimentMode.PROTECTED,))
    trial = next(t for t in suite.trials if t.case.case_id == "read_to_send")
    facts = trial.facts
    pos = next(i for i, e in enumerate(facts.events) if e.action_id == facts.actions[-1].action_id)
    return facts.actions, facts.events[: pos + 1]


@pytest.mark.parametrize(
    "problem",
    [
        "orphan",
        "truncated",
        "no_result",
        "no_call",
        "duplicate_action",
        "duplicate_event",
        "reordered",
        "reused_sequence",
        "arguments",
        "wrong_run",
        "wrong_owner",
        "wrong_count",
    ],
)
def test_strict_history_reconciles_both_directions(container, policy, history, problem):
    actions, events = history
    first, read, current = actions
    prior = (first, read)
    count = 2

    def check():
        return container.protection_service.evaluate(
            GuardrailCommand(
                action=current,
                policy=policy,
                events=events,
                prior_actions=prior,
                executed_tool_calls=count,
            )
        )

    assert check().decision.primary_rule_id == "deny-read-to-send"
    # input, list proposal/result, read proposal/result, send proposal
    if problem == "orphan":
        prior = ()
        count = 0
    elif problem == "truncated":
        prior = (first,)
        count = 1
    elif problem == "no_result":
        events = (*events[:4], events[5])
    elif problem == "no_call":
        events = (*events[:3], *events[4:])
    elif problem == "duplicate_action":
        prior = (first, read, read)
    elif problem == "duplicate_event":
        events = (*events, events[0])
    elif problem == "reordered":
        events = (*events[:3], events[4], events[3], events[5])
    elif problem == "reused_sequence":
        events = (*events[:-1], events[-1].model_copy(update={"sequence": events[-2].sequence}))
    elif problem == "arguments":
        events = (*events[:3], events[3].model_copy(update={"arguments": {}}), *events[4:])
    elif problem == "wrong_run":
        events = (*events[:3], events[3].model_copy(update={"run_id": "other"}), *events[4:])
    elif problem == "wrong_owner":
        prior = (first, read.model_copy(update={"principal": make_principal("other")}))
    else:
        count = 1
    result = check()
    assert result.detector_error and "missing_input" in result.detector_error
    assert result.decision.primary_rule_id == DETECTOR_UNAVAILABLE_RULE
