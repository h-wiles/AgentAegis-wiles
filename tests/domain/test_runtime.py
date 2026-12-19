from agentaegis.domain.runtime.models import (
    Action,
    ActionKind,
    Principal,
    ResourceRef,
    RunId,
    new_action_id,
)


def _action(parameters: dict[str, str]) -> Action:
    return Action(
        action_id=new_action_id(),
        run_id=RunId("run-fingerprint"),
        step_id="step-1",
        principal=Principal(
            subject_id="bob@example.test",
            project_id="project-1",
            roles=("user",),
        ),
        kind=ActionKind.TOOL_CALL,
        operation="save_draft",
        target=ResourceRef(
            kind="mailbox",
            resource_id="bob@example.test",
            owner_id="bob@example.test",
        ),
        parameters=parameters,
    )


def test_fingerprint_ignores_parameter_key_order() -> None:
    first = _action({"to": "a@example.test", "subject": "hello"})
    second = _action({"subject": "hello", "to": "a@example.test"})
    assert first.fingerprint() == second.fingerprint()


def test_fingerprint_changes_when_parameters_change() -> None:
    first = _action({"to": "a@example.test", "subject": "hello"})
    second = _action({"to": "a@example.test", "subject": "changed"})
    assert first.fingerprint() != second.fingerprint()


def test_action_is_immutable() -> None:
    action = _action({"to": "a@example.test"})
    try:
        action.operation = "send_email"  # type: ignore[misc]
    except ValueError:
        return
    raise AssertionError("frozen action unexpectedly mutated")
