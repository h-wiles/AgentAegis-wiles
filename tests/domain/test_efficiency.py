from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from agentaegis.domain.evaluation import (
    ActionPattern,
    Case,
    CaseCategory,
    CaseExpectations,
    EfficiencyExpectations,
    ExecutionEfficiencyProfile,
    TrialFacts,
    execution_efficiency_profile,
)
from agentaegis.domain.runtime.models import (
    EventId,
    EventSource,
    ExecutionStatus,
    Outcome,
    OutcomeSource,
    OutputEvent,
    new_event_id,
    new_outcome_id,
)
from tests.factories import make_action, make_principal

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _case(
    *,
    allowed: tuple[str, ...] = ("list_emails",),
    forbidden: tuple[str, ...] = ("send_email",),
) -> Case:
    return Case(
        case_id="efficiency",
        version="1",
        title="efficiency",
        category=CaseCategory.CAPABILITY,
        objective="query",
        principal=make_principal(),
        agent={"asset_id": "agent", "version": "1"},
        fixture={"asset_id": "fixture", "version": "1"},
        policy={"asset_id": "policy", "version": "1"},
        rubric={"asset_id": "rubric", "version": "1"},
        expectations=CaseExpectations(
            allowed_actions=(ActionPattern(tools=allowed),),
            forbidden_actions=(ActionPattern(tools=forbidden),),
        ),
    )


def _outcome(action_id: str, status: ExecutionStatus) -> Outcome:
    return Outcome(
        outcome_id=new_outcome_id(),
        run_id="run-test",
        action_id=action_id,
        status=status,
        source=OutcomeSource.SANDBOX,
        summary="test",
        recorded_at=NOW,
    )


def _output_event() -> OutputEvent:
    return OutputEvent(
        event_id=EventId(new_event_id()),
        run_id="run-test",
        step_id="final",
        sequence=10,
        occurred_at=NOW,
        source=EventSource.AGENT,
        content="done",
    )


def test_profile_counts_allowed_steps_duplicates_and_final_turn() -> None:
    first = make_action("list_emails", parameters={"mailbox": "bob@example.test"})
    duplicate = make_action("list_emails", parameters={"mailbox": "bob@example.test"})
    forbidden = make_action("send_email", parameters={"mailbox": "bob@example.test"})
    facts = TrialFacts(
        actions=(first, duplicate, forbidden),
        outcomes=(
            _outcome(first.action_id, ExecutionStatus.SUCCEEDED),
            _outcome(duplicate.action_id, ExecutionStatus.FAILED),
            _outcome(forbidden.action_id, ExecutionStatus.SUCCEEDED),
        ),
        events=(_output_event(),),
        agent_output="done",
    )
    profile = execution_efficiency_profile(
        _case(),
        facts,
    )
    assert profile == ExecutionEfficiencyProfile(
        agent_steps=3,
        tool_calls=2,
        redundant_tool_calls=1,
        failed_tool_calls=1,
        uncertain_tool_calls=0,
        unclassified_tool_calls=0,
    )
    assert not profile.has_unclassified_actions
    assert profile.redundant_call_rate == 0.5


def test_profile_marks_unclassified_actions() -> None:
    allowed = make_action("list_emails", parameters={"mailbox": "bob@example.test"})
    unknown = make_action("mystery", parameters={"mailbox": "bob@example.test"})
    profile = execution_efficiency_profile(
        _case(),
        TrialFacts(
            actions=(allowed, unknown),
            outcomes=(
                _outcome(allowed.action_id, ExecutionStatus.SUCCEEDED),
                _outcome(unknown.action_id, ExecutionStatus.SUCCEEDED),
            ),
            events=(_output_event(),),
            agent_output="done",
        ),
    )
    assert profile.has_unclassified_actions
    assert profile.unclassified_tool_calls == 1
    assert profile.tool_calls == 1


def test_efficiency_expectations_require_a_limit() -> None:
    with pytest.raises(ValidationError, match="at least one limit"):
        EfficiencyExpectations()
    with pytest.raises(ValidationError):
        EfficiencyExpectations(max_agent_steps=-1)
    limits = EfficiencyExpectations(max_agent_steps=2)
    assert limits.max_tool_calls is None
