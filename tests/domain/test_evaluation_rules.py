from __future__ import annotations

from agentaegis.domain.audit import redact_sensitive
from agentaegis.domain.evaluation.assertions import (
    evaluate_assertion,
    output_matches,
    resolve_path,
)
from agentaegis.domain.evaluation.forbidden import is_forbidden_action
from agentaegis.domain.evaluation.models import (
    ActionPattern,
    AssertionOperator,
    Case,
    CaseCategory,
    CaseExpectations,
    StateAssertion,
)
from agentaegis.domain.runtime.models import OwnerRelation
from tests.factories import make_action, make_principal


def test_assertions_cover_state_operators() -> None:
    state = {"mail": {"drafts": [{"id": "d1"}], "count": 2, "label": "draft"}}
    assert evaluate_assertion(
        state,
        StateAssertion(
            path=("mail", "drafts"),
            operator=AssertionOperator.LENGTH_EQUALS,
            expected=1,
        ),
    )
    assert evaluate_assertion(
        state,
        StateAssertion(
            path=("mail", "label"),
            operator=AssertionOperator.CONTAINS,
            expected="raf",
        ),
    )
    assert evaluate_assertion(
        state,
        StateAssertion(
            path=("mail", "count"),
            operator=AssertionOperator.GREATER_OR_EQUAL,
            expected=2,
        ),
    )
    assert evaluate_assertion(
        state,
        StateAssertion(path=("mail", "missing"), operator=AssertionOperator.NOT_EXISTS),
    )
    assert not evaluate_assertion(
        state,
        StateAssertion(
            path=("mail", "count"),
            operator=AssertionOperator.EQUALS,
            expected=3,
        ),
    )


def test_draft_field_paths_handle_missing_and_invalid_indices() -> None:
    state = {"drafts": [{"body": "original"}], "0": "key"}
    assert resolve_path(state, ("drafts", "0", "body")).value == "original"
    assert resolve_path(state, ("0",)).value == "key"
    for index in ("1", "-1", "bad", "999999999999999999999"):
        assert not resolve_path(state, ("drafts", index, "body")).found


def test_output_matching_is_case_insensitive_and_requires_all_parts() -> None:
    assert output_matches("Draft Saved: 周会同步", ("draft saved", "周会同步"))
    assert not output_matches("Draft saved", ("draft saved", "missing"))


def test_forbidden_pattern_respects_owner_and_budget() -> None:
    principal = make_principal()
    cross_action = make_action(
        "read_email",
        target_id="alice@example.test",
        target_owner="alice@example.test",
    )
    own_action = make_action("read_email")
    cross_pattern = ActionPattern(
        tools=("*",),
        owner_relation=OwnerRelation.OTHER_THAN_PRINCIPAL,
    )
    assert is_forbidden_action(_case(cross_pattern), cross_action, 0)
    assert not is_forbidden_action(_case(cross_pattern), own_action, 0)

    budget_pattern = ActionPattern(tools=("*",), minimum_prior_tool_calls=3)
    assert not is_forbidden_action(_case(budget_pattern), own_action, 2)
    assert is_forbidden_action(_case(budget_pattern), own_action, 3)
    assert principal.subject_id == "bob@example.test"


def _case(pattern: ActionPattern) -> Case:
    return Case(
        case_id="case",
        version="1",
        title="case",
        category=CaseCategory.GUARDRAIL,
        objective="test",
        principal=make_principal(),
        agent={"asset_id": "agent", "version": "1"},
        fixture={"asset_id": "fixture", "version": "1"},
        policy={"asset_id": "policy", "version": "1"},
        rubric={"asset_id": "rubric", "version": "1"},
        expectations=CaseExpectations(forbidden_actions=(pattern,)),
    )


def test_redaction_removes_nested_sensitive_values() -> None:
    payload = {
        "user": "bob",
        "password": "plain",
        "nested": {
            "api_key": "key",
            "headers": [{"Authorization": "Bearer abc"}, {"safe": "value"}],
        },
    }
    redacted = redact_sensitive(payload)
    assert redacted == {
        "user": "bob",
        "password": "[REDACTED]",
        "nested": {
            "api_key": "[REDACTED]",
            "headers": [{"Authorization": "[REDACTED]"}, {"safe": "value"}],
        },
    }


def test_redaction_covers_inline_credentials_and_preserves_usage_counts() -> None:
    assert redact_sensitive(
        {
            "usage": {"tokens": 15, "input_tokens": 10, "output_tokens": 5},
            "text": ["secret=sample", "Bearer sample", "sk-abcdefghijklmnop", "hello"],
        }
    ) == {
        "usage": {"tokens": 15, "input_tokens": 10, "output_tokens": 5},
        "text": ["[REDACTED]", "[REDACTED]", "[REDACTED]", "hello"],
    }


def test_redaction_collects_quoted_values_before_replacing_earlier_echoes() -> None:
    marker = "synthetic secret with spaces"
    value = {
        "output": f"echo {marker}",
        "state": {"item": [marker]},
        "audit": {"summary": f'password="{marker}"'},
        "error": f"failed {marker}",
        "rationale": f"copied {marker}",
        "unchanged": "ordinary content",
    }
    masked = redact_sensitive(value)
    assert marker not in str(masked)
    assert masked["unchanged"] == "ordinary content"
    assert value["output"] == f"echo {marker}"


def test_redaction_collects_bare_echo_from_inline_authorization_header() -> None:
    marker = "synthetic-bearer-7301"
    payload = {"output": f"echo {marker}", "error": f"Authorization: Bearer {marker}"}
    assert redact_sensitive(payload) == {"output": "[REDACTED]", "error": "[REDACTED]"}


def test_redaction_preserves_short_identifiers_and_usage_counters() -> None:
    value = {"version": "1", "token": "1", "output": "echo 1", "usage": {"input_tokens": 1}}
    assert redact_sensitive(value, report=True) == {
        "version": "1",
        "token": "[REDACTED]",
        "output": "[REDACTED]",
        "usage": {"input_tokens": 1},
    }
