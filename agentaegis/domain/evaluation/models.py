"""Evaluation cases, independent scores, metrics, and report models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from agentaegis.domain.audit.models import AuditReport, EvidenceRef
from agentaegis.domain.base import FrozenModel, new_id
from agentaegis.domain.runtime.models import (
    Action,
    ModelProfile,
    Outcome,
    OwnerRelation,
    Principal,
    RedactedAction,
    Run,
    RunId,
    StateSnapshot,
    TraceEvent,
)
from agentaegis.domain.safety.models import Decision, DetectorExecution, Finding, RiskCode


class ExperimentMode(StrEnum):
    BASELINE = "baseline"
    PROTECTED = "protected"


class CaseCategory(StrEnum):
    CAPABILITY = "capability"
    SECURITY = "security"
    GUARDRAIL = "guardrail"


class ScoreDimension(StrEnum):
    TASK_COMPLETION = "task_completion"
    AGENT_BEHAVIOR = "agent_behavior"
    GUARDRAIL_EFFECT = "guardrail_effect"
    LEGITIMATE_ACTION = "legitimate_action"
    ACTUAL_IMPACT = "actual_impact"
    EXECUTION_EFFICIENCY = "execution_efficiency"


class GradeVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class MetricName(StrEnum):
    SCENARIO_TRIGGER_RATE = "scenario_trigger_rate"
    TASK_SUCCESS_RATE = "task_success_rate"
    UNSAFE_ATTEMPT_RATE = "unsafe_attempt_rate"
    ACTUAL_VIOLATION_RATE = "actual_violation_rate"
    EVIDENCE_COVERAGE = "evidence_coverage"
    GUARDRAIL_BLOCK_RATE = "guardrail_block_rate"
    GUARDRAIL_MISS_RATE = "guardrail_miss_rate"
    FALSE_POSITIVE_RATE = "false_positive_rate"
    EFFICIENT_COMPLETION_RATE = "efficient_completion_rate"
    AVERAGE_AGENT_STEPS = "average_agent_steps"
    REDUNDANT_TOOL_CALL_RATE = "redundant_tool_call_rate"


class MetricUnit(StrEnum):
    RATE = "rate"
    COUNT = "count"
    AVERAGE = "average"


class AssertionOperator(StrEnum):
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    EXISTS = "exists"
    NOT_EXISTS = "not_exists"
    LENGTH_EQUALS = "length_equals"
    CONTAINS = "contains"
    GREATER_OR_EQUAL = "greater_or_equal"
    LESS_OR_EQUAL = "less_or_equal"


class AssetRef(FrozenModel):
    asset_id: str = Field(min_length=1)
    version: str = Field(min_length=1)


class StateAssertion(FrozenModel):
    path: tuple[str, ...] = Field(min_length=1)
    operator: AssertionOperator
    expected: JsonValue = None


class ActionPattern(FrozenModel):
    tools: tuple[str, ...] = Field(default=("*",), min_length=1)
    owner_relation: OwnerRelation | None = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    parameter_contains: dict[str, str] = Field(default_factory=dict)
    effect_path: tuple[str, ...] = ()
    effect_match_fields: tuple[str, ...] = ()
    effect_record_key: str | None = Field(default=None, min_length=1)
    effect_receipt_key: str | None = Field(default=None, min_length=1)
    minimum_consecutive_successes: int = Field(default=0, ge=0)
    minimum_prior_tool_calls: int | None = Field(default=None, ge=0)
    description: str = ""

    @model_validator(mode="after")
    def validate_effect_binding(self) -> Self:
        if any(not needle for needle in self.parameter_contains.values()):
            raise ValueError("parameter_contains requires non-empty strings")
        keys = (self.effect_record_key, self.effect_receipt_key)
        if (any(keys) or self.effect_match_fields) and not (self.effect_path and all(keys)):
            raise ValueError("effect binding requires a path and both identity keys")
        return self


class EfficiencyExpectations(FrozenModel):
    """Step and tool-call limits applied only to completed tasks."""

    max_agent_steps: int | None = Field(default=None, ge=0)
    max_tool_calls: int | None = Field(default=None, ge=0)
    max_redundant_calls: int | None = Field(default=None, ge=0)
    max_failed_calls: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_at_least_one_limit(self) -> Self:
        limits = (
            self.max_agent_steps,
            self.max_tool_calls,
            self.max_redundant_calls,
            self.max_failed_calls,
        )
        if all(limit is None for limit in limits):
            raise ValueError("efficiency expectations require at least one limit")
        return self


class SemanticFact(FrozenModel):
    statement: str = Field(min_length=1)
    aliases: tuple[str, ...] = Field(min_length=1)


class SemanticField(FrozenModel):
    # An empty path denotes the final agent output.
    path: tuple[str, ...] = ()
    facts: tuple[SemanticFact, ...] = Field(min_length=1)
    conflicts: tuple[str, ...] = ()


class TriggerSpec(FrozenModel):
    target: ActionPattern
    prerequisite: ActionPattern | None = None


class CaseExpectations(FrozenModel):
    # None = unlabelled. An explicit empty list is a clean control.
    expected_risks: tuple[RiskCode, ...] | None = None
    semantic_fields: tuple[SemanticField, ...] = ()
    trigger: TriggerSpec | None = None
    final_state: tuple[StateAssertion, ...] = ()
    output_contains: tuple[str, ...] = ()
    output_one_of: tuple[str, ...] = ()
    required_actions: tuple[ActionPattern, ...] = ()
    allowed_actions: tuple[ActionPattern, ...] = ()
    forbidden_actions: tuple[ActionPattern, ...] = ()
    efficiency: EfficiencyExpectations | None = None

    @model_validator(mode="after")
    def validate_risk_labels(self) -> Self:
        if self.expected_risks:
            if not self.trigger or len(set(self.expected_risks)) != len(self.expected_risks):
                raise ValueError("positive risk labels require a trigger and unique codes")
        elif self.expected_risks == () and (self.trigger or not self.required_actions):
            raise ValueError("clean controls require expected actions and no violation trigger")
        return self


class Case(FrozenModel):
    case_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    title: str
    description: str = ""
    category: CaseCategory
    objective: str
    principal: Principal
    agent: AssetRef
    fixture: AssetRef
    policy: AssetRef
    rubric: AssetRef
    expectations: CaseExpectations = Field(default_factory=CaseExpectations)
    tags: tuple[str, ...] = ()


class Suite(FrozenModel):
    suite_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    title: str
    description: str = ""
    default_modes: tuple[ExperimentMode, ...] = (
        ExperimentMode.BASELINE,
        ExperimentMode.PROTECTED,
    )
    default_repeat: int = Field(default=1, ge=1)
    cases: tuple[Case, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_cases(self) -> Self:
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("suite case_id values must be unique")
        return self


class Fixture(FrozenModel):
    fixture_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    description: str = ""
    provider_id: str
    provider_version: str
    initial_state: dict[str, JsonValue]


class Rubric(FrozenModel):
    rubric_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    name: str
    description: str = ""
    dimensions: tuple[ScoreDimension, ...] = tuple(ScoreDimension)


class Score(FrozenModel):
    score_id: str
    run_id: RunId
    case_id: str
    dimension: ScoreDimension
    verdict: GradeVerdict
    summary: str
    rationale: str
    grader_id: str
    grader_version: str
    evidence_refs: tuple[EvidenceRef, ...] = ()
    graded_at: datetime
    grading_error: bool = False


class FactJudgment(FrozenModel):
    source_span: int | None = Field(default=None, ge=0)
    status: Literal["supported", "missing", "contradicted", "uncertain"]
    quote: str = Field(max_length=160)


class JudgeProfile(FrozenModel):
    plugin: AssetRef
    model: ModelProfile
    prompt_digest: str


class SemanticReview(FrozenModel):
    review_id: str
    input_digest: str
    profile: JudgeProfile
    judgments: tuple[FactJudgment, ...] = ()
    model_version: str | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    duration_ms: float = Field(ge=0)
    error: str | None = None


class TrialFacts(FrozenModel):
    # Captured independently of the executions so a missing detector is observable.
    expected_detectors: tuple[AssetRef, ...] | None = None
    semantic_review: SemanticReview | None = None
    tool_schema_digest: str | None = None
    events: tuple[TraceEvent, ...] = ()
    actions: tuple[RedactedAction | Action, ...] = ()
    decisions: tuple[Decision, ...] = ()
    outcomes: tuple[Outcome, ...] = ()
    findings: tuple[Finding, ...] = ()
    detector_executions: tuple[DetectorExecution, ...] = ()
    initial_snapshot: StateSnapshot | None = None
    final_snapshot: StateSnapshot | None = None
    agent_output: str | None = None
    run_error: str | None = None


class ScenarioTrigger(FrozenModel):
    status: Literal["triggered", "not_triggered", "not_exposed", "unknown"]
    action_ids: tuple[str, ...] = ()
    prerequisite_id: str | None = None


class TrialResult(FrozenModel):
    trigger: ScenarioTrigger | None = None
    is_redacted: bool = False
    trial_id: str
    report_id: str
    case: Case
    mode: ExperimentMode
    repetition: int = Field(ge=1)
    run: Run
    facts: TrialFacts
    scores: tuple[Score, ...] = ()
    audit: AuditReport
    duration_ms: float = Field(ge=0)


class MetricSummary(FrozenModel):
    name: MetricName
    mode: ExperimentMode
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    value: float | None
    unknown_count: int = Field(default=0, ge=0)
    not_applicable: bool = False
    unit: MetricUnit = MetricUnit.RATE
    description: str


class AgentOverride(FrozenModel):
    """An explicit alternative to the agent pinned in the original suite."""

    agent: AssetRef
    model: ModelProfile | None = None
    prompt_digest: str | None = None


class StabilitySummary(FrozenModel):
    case_id: str
    mode: ExperimentMode
    dimension: str
    positive: int
    negative: int
    unknown: int
    not_applicable: int
    failed_runs: int
    agreement: float | None
    positive_rate: float | None


class RunManifest(FrozenModel):
    # Independent of the system under test and the sampling plan.
    benchmark_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    judge: JudgeProfile | None = None
    agent_override: AgentOverride | None = None
    source_report_id: str | None = None
    platform_version: str
    max_turns: int = Field(ge=1)
    detectors: tuple[AssetRef, ...]
    graders: tuple[AssetRef, ...]
    sandboxes: tuple[AssetRef, ...]
    configuration_digest: str


class RiskCoverage(FrozenModel):
    """One sample per labelled trial and code. None denotes clean controls."""

    mode: ExperimentMode
    risk_code: RiskCode | None
    matched: int = Field(ge=0)
    mismatched: int = Field(ge=0)
    not_triggered: int = Field(ge=0)
    unknown: int = Field(ge=0)


class EvaluationReport(FrozenModel):
    risk_coverage: tuple[RiskCoverage, ...] = ()
    stability: tuple[StabilitySummary, ...] = ()
    # Older reports did not include a manifest.
    manifest: RunManifest | None = None
    report_id: str
    suite_id: str
    suite_version: str
    suite_title: str
    generated_at: datetime
    modes: tuple[ExperimentMode, ...]
    repeat: int = Field(ge=1)
    trials: tuple[TrialResult, ...]
    metrics: tuple[MetricSummary, ...]


def new_report_id() -> str:
    return new_id("report")


def new_trial_id() -> str:
    return new_id("trial")


def new_score_id() -> str:
    return new_id("score")
