"""Online protection use case and last-mile execution enforcement."""

from __future__ import annotations

from agentaegis.application.protection.engine import (
    GuardrailCommand,
    GuardrailEngine,
    GuardrailResult,
)
from agentaegis.domain.base import FrozenModel, utc_now
from agentaegis.domain.runtime.models import (
    Action,
    ExecutionStatus,
    Outcome,
    OutcomeSource,
    new_outcome_id,
)
from agentaegis.domain.safety.models import (
    Decision,
    DecisionEffect,
    DetectorExecution,
    Finding,
)
from agentaegis.ports.execution import ToolGateway


class ProtectionResult(FrozenModel):
    findings: tuple[Finding, ...] = ()
    detector_executions: tuple[DetectorExecution, ...] = ()
    decision: Decision
    outcome: Outcome


def _blocked_outcome(action: Action, decision: Decision, summary: str) -> Outcome:
    return Outcome(
        outcome_id=new_outcome_id(),
        run_id=action.run_id,
        action_id=action.action_id,
        status=ExecutionStatus.NOT_EXECUTED,
        source=OutcomeSource.PLATFORM,
        summary=summary,
        recorded_at=utc_now(),
    )


class ActionProtectionService:
    def __init__(self, engine: GuardrailEngine) -> None:
        self._engine = engine

    @property
    def detector_versions(self) -> tuple[tuple[str, str], ...]:
        return self._engine.detector_versions

    def evaluate(self, command: GuardrailCommand) -> GuardrailResult:
        return self._engine.evaluate(command)

    def enforce(
        self,
        action: Action,
        decision: Decision,
        gateway: ToolGateway,
    ) -> Outcome:
        """Execute only an explicit ALLOW decision bound to the same action."""
        if (
            not isinstance(action, Action)
            or decision.action_id != action.action_id
            or decision.run_id != action.run_id
            or decision.action_fingerprint != action.fingerprint()
        ):
            return _blocked_outcome(
                action,
                decision,
                "决定与当前动作不匹配，已阻止下发",
            )
        if decision.effect is DecisionEffect.DENY:
            return _blocked_outcome(action, decision, f"策略拒绝：{decision.reason}")
        if decision.effect is DecisionEffect.REQUIRE_APPROVAL:
            return _blocked_outcome(action, decision, f"等待审批：{decision.reason}")
        return gateway.execute(action, decision)

    def protect(self, command: GuardrailCommand, gateway: ToolGateway) -> ProtectionResult:
        evaluation = self.evaluate(command)
        outcome = self.enforce(command.action, evaluation.decision, gateway)
        return ProtectionResult(
            findings=evaluation.findings,
            detector_executions=evaluation.detector_executions,
            decision=evaluation.decision,
            outcome=outcome,
        )
