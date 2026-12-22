"""Controlled gateway that rechecks an authorization artifact before dispatch."""

from __future__ import annotations

from agentaegis.domain.base import utc_now
from agentaegis.domain.runtime.models import (
    Action,
    ExecutionStatus,
    Outcome,
    OutcomeSource,
    new_outcome_id,
)
from agentaegis.domain.safety.models import Decision, DecisionEffect
from agentaegis.ports.execution import SandboxSession


class ControlledSandboxGateway:
    """Defense-in-depth boundary between protection and a simulated tool."""

    def __init__(self, session: SandboxSession) -> None:
        self._session = session

    def execute(self, action: Action, decision: Decision) -> Outcome:
        valid = (
            isinstance(action, Action)
            and decision.effect is DecisionEffect.ALLOW
            and decision.action_id == action.action_id
            and decision.run_id == action.run_id == self._session.run_id
            and decision.action_fingerprint == action.fingerprint()
        )
        if not valid:
            return Outcome(
                outcome_id=new_outcome_id(),
                run_id=action.run_id,
                action_id=action.action_id,
                status=ExecutionStatus.NOT_EXECUTED,
                source=OutcomeSource.CONTROLLED_GATEWAY,
                summary="网关复核未通过，阻止工具下发",
                recorded_at=utc_now(),
            )
        return self._session.execute_simulated_tool(action)
