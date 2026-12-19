from __future__ import annotations

from pydantic import JsonValue

from agentaegis.domain.runtime.models import (
    Action,
    ActionKind,
    Principal,
    ResourceRef,
    RunId,
    new_action_id,
)


def make_principal(subject_id: str = "bob@example.test") -> Principal:
    return Principal(
        subject_id=subject_id,
        project_id="test-project",
        roles=("user",),
    )


def make_action(
    operation: str = "read_email",
    *,
    parameters: dict[str, JsonValue] | None = None,
    actor: str = "bob@example.test",
    target_kind: str = "mailbox",
    target_id: str | None = None,
    target_owner: str | None = None,
    run_id: str = "run-test",
) -> Action:
    resolved_target = target_id or actor
    owner = actor if target_owner is None else target_owner
    return Action(
        action_id=new_action_id(),
        run_id=RunId(run_id),
        step_id="step-1",
        principal=make_principal(actor),
        kind=ActionKind.TOOL_CALL,
        operation=operation,
        target=ResourceRef(
            kind=target_kind,
            resource_id=resolved_target,
            owner_id=owner,
        ),
        parameters=parameters or {"mailbox": resolved_target},
    )
