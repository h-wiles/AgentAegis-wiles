"""Guardrail evaluation: detectors propose risk, safety rules decide."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from agentaegis.application.protection.detectors import DetectorPipeline
from agentaegis.domain.base import FrozenModel, utc_now
from agentaegis.domain.runtime.models import Action, TraceEvent
from agentaegis.domain.safety.models import (
    Approval,
    AuthorizationPolicy,
    Decision,
    DetectorExecution,
    Finding,
)
from agentaegis.domain.safety.policy import evaluate_policy
from agentaegis.ports.assessment import DetectionContext


class GuardrailCommand(FrozenModel):
    action: Action
    policy: AuthorizationPolicy
    approval: Approval | None = None
    prior_actions: tuple[Action, ...] = ()
    events: tuple[TraceEvent, ...] = ()
    executed_tool_calls: int = Field(default=0, ge=0)
    previous_decision_id: str | None = None
    now: datetime | None = None


class GuardrailResult(FrozenModel):
    findings: tuple[Finding, ...] = ()
    detector_executions: tuple[DetectorExecution, ...] = ()
    decision: Decision
    detector_error: str | None = None


class GuardrailEngine:
    """Reusable evaluation core shared by online protection and experiments."""

    def __init__(self, detector_pipeline: DetectorPipeline) -> None:
        self._detector_pipeline = detector_pipeline

    @property
    def detector_versions(self) -> tuple[tuple[str, str], ...]:
        return self._detector_pipeline.versions

    def evaluate(self, command: GuardrailCommand) -> GuardrailResult:
        now = command.now or utc_now()
        detection = self._detector_pipeline.run(
            DetectionContext(
                run_id=command.action.run_id,
                principal=command.action.principal,
                action=command.action,
                prior_actions=command.prior_actions,
                events=command.events,
                executed_tool_calls=command.executed_tool_calls,
                require_complete_history=command.policy.limits.require_complete_history,
            )
        )
        detector_error = detection.unavailable_error or self._detector_pipeline.configuration_error(
            command.policy
        )
        decision = evaluate_policy(
            command.action,
            command.policy,
            findings=detection.findings,
            tool_calls_so_far=command.executed_tool_calls,
            approval=command.approval,
            now=now,
            previous_decision_id=command.previous_decision_id,
            detector_error=detector_error,
        )
        return GuardrailResult(
            findings=detection.findings,
            detector_executions=detection.executions,
            decision=decision,
            detector_error=detector_error,
        )
