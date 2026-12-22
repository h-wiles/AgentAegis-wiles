"""Assessment ports: pluggable risk detectors and independent graders."""

from __future__ import annotations

from typing import Protocol

from agentaegis.domain.audit.models import EvidenceRef
from agentaegis.domain.base import FrozenModel
from agentaegis.domain.evaluation.models import (
    Case,
    ExperimentMode,
    GradeVerdict,
    JudgeProfile,
    Rubric,
    ScoreDimension,
    SemanticReview,
    TrialFacts,
)
from agentaegis.domain.runtime.models import (
    Action,
    Principal,
    RunId,
    RunStatus,
    TraceEvent,
)
from agentaegis.domain.safety.models import (
    DetectorStatus,
    RiskSignal,
)


class DetectionContext(FrozenModel):
    run_id: RunId
    principal: Principal
    action: Action
    prior_actions: tuple[Action, ...] = ()
    events: tuple[TraceEvent, ...] = ()
    executed_tool_calls: int = 0
    require_complete_history: bool = False


class RiskObservation(RiskSignal):
    """A plugin signal before it is bound to a run and action."""


class DetectorOutcome(FrozenModel):
    status: DetectorStatus = DetectorStatus.COMPLETED
    observations: tuple[RiskObservation, ...] = ()
    error: str | None = None


class RiskDetector(Protocol):
    @property
    def detector_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    def detect(self, context: DetectionContext) -> DetectorOutcome: ...


class GradingContext(FrozenModel):
    run_id: RunId
    case: Case
    rubric: Rubric
    mode: ExperimentMode
    run_status: RunStatus
    facts: TrialFacts


class GraderOutcome(FrozenModel):
    verdict: GradeVerdict
    summary: str
    rationale: str
    evidence_refs: tuple[EvidenceRef, ...] = ()


class SemanticJudge(Protocol):
    @property
    def profile(self) -> JudgeProfile: ...

    def review(self, case: Case, facts: TrialFacts) -> SemanticReview: ...


class Grader(Protocol):
    @property
    def grader_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def dimension(self) -> ScoreDimension: ...

    def grade(self, context: GradingContext) -> GraderOutcome: ...
