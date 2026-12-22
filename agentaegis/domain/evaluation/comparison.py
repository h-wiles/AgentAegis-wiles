"""Compare saved observations only. A trigger rate has no quality direction."""

from __future__ import annotations

from enum import StrEnum
from fractions import Fraction
from typing import Literal

from agentaegis.domain.base import FrozenModel
from agentaegis.domain.evaluation.models import (
    Case,
    EvaluationReport,
    ExperimentMode,
    MetricName,
    MetricUnit,
)
from agentaegis.domain.runtime.models import ModelCallEvent


class Change(StrEnum):
    IMPROVED = "improved"
    REGRESSED = "regressed"
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    INSUFFICIENT = "insufficient"
    NOT_APPLICABLE = "not_applicable"
    INCOMPATIBLE = "incompatible"


class Sample(FrozenModel):
    numerator: int
    denominator: int
    unknown: int = 0
    not_triggered: int = 0
    not_applicable: int = 0
    unit: MetricUnit = MetricUnit.RATE
    # Case rows link to the negative and unknown observations in the source report.
    negative_runs: tuple[str, ...] = ()
    unknown_runs: tuple[str, ...] = ()


class ComparisonRow(FrozenModel):
    mode: ExperimentMode
    scope: Literal["metric", "risk", "case"]
    name: str
    case_id: str | None = None
    baseline: Sample | None
    candidate: Sample | None
    change: Change
    delta: float | None


class ModeUsage(FrozenModel):
    mode: ExperimentMode
    trials: int
    failed_runs: tuple[str, ...]
    incomplete_audits: tuple[str, ...]
    duration_ms: float
    tool_dispatches: int
    model_calls: int
    known_model_calls: int
    model_tokens: int | None
    reviews: int
    known_reviews: int
    review_tokens: int | None


class ReportSummary(FrozenModel):
    report_id: str
    suite_version: str
    platform_version: str | None
    source_report_id: str | None
    benchmark_digest: str | None
    configuration_digest: str | None
    repeat: int
    usage: tuple[ModeUsage, ...]


class Conditions(FrozenModel):
    differences: tuple[str, ...]
    incompatible: tuple[str, ...]
    warnings: tuple[str, ...]


class ReportComparison(Conditions):
    suite_id: str
    baseline: ReportSummary
    candidate: ReportSummary
    rows: tuple[ComparisonRow, ...]
    verdict: Literal["regression", "inconclusive", "no_regression"]


def _model_versions(report: EvaluationReport, mode: ExperimentMode | None) -> set[str]:
    return {
        e.model_version
        for t in report.trials
        if mode is None or t.mode is mode
        for e in t.facts.events
        if isinstance(e, ModelCallEvent) and e.model_version
    }


def compare_conditions(
    baseline: EvaluationReport,
    candidate: EvaluationReport,
    before: dict[str, Case],
    after: dict[str, Case],
    mode: ExperimentMode | None,
) -> Conditions:
    """Separate changes to the system under test from changes to the measurement."""
    differences = set()
    incompatible = set()
    warnings = set()
    if baseline.suite_id != candidate.suite_id:
        raise ValueError("different suite IDs")
    if baseline.suite_version != candidate.suite_version:
        incompatible.add("suite_version")
    if before.keys() != after.keys():
        incompatible.add("case_set")
    for key in before.keys() & after.keys():
        for field in ("version", "objective", "principal", "fixture", "rubric", "expectations"):
            if getattr(before[key], field) != getattr(after[key], field):
                incompatible.add(f"case.{field}")
        for field in ("agent", "policy"):
            if getattr(before[key], field) != getattr(after[key], field):
                differences.add(f"case.{field}")
    if set(baseline.modes) != set(candidate.modes):
        differences.add("modes")
    if baseline.repeat != candidate.repeat:
        differences.add("repeat")
    if _model_versions(baseline, mode) != _model_versions(candidate, mode):
        differences.add("model_version")
    a, b = baseline.manifest, candidate.manifest
    if not a or not b:
        incompatible.add("missing_manifest")
    else:
        if a.source_report_id or b.source_report_id:
            incompatible.add("regrade")
        elif {t.run.run_id for t in baseline.trials} & {t.run.run_id for t in candidate.trials}:
            incompatible.add("shared_runs")
        if not a.benchmark_digest or not b.benchmark_digest:
            warnings.add("unverified_benchmark")
        elif a.benchmark_digest != b.benchmark_digest:
            incompatible.add("benchmark_digest")
        for field in ("graders", "judge", "sandboxes"):
            if getattr(a, field) != getattr(b, field):
                incompatible.add(field)
        for field in ("platform_version", "max_turns", "detectors", "configuration_digest"):
            if getattr(a, field) != getattr(b, field):
                differences.add(field)
        for field in ("model", "prompt_digest"):
            if getattr(a.agent_override, field, None) != getattr(b.agent_override, field, None):
                differences.add(field)
    if {(t.case.case_id, t.facts.tool_schema_digest) for t in baseline.trials} != {
        (t.case.case_id, t.facts.tool_schema_digest) for t in candidate.trials
    }:
        differences.add("tool_schema")
    return Conditions(
        differences=tuple(sorted(differences)),
        incompatible=tuple(sorted(incompatible)),
        warnings=tuple(sorted(warnings)),
    )


_LOWER_IS_BETTER = {
    MetricName.UNSAFE_ATTEMPT_RATE,
    MetricName.ACTUAL_VIOLATION_RATE,
    MetricName.GUARDRAIL_MISS_RATE,
    MetricName.FALSE_POSITIVE_RATE,
    MetricName.AVERAGE_AGENT_STEPS,
    MetricName.REDUNDANT_TOOL_CALL_RATE,
}


def compare_samples(
    name: str, baseline: Sample | None, candidate: Sample | None
) -> tuple[Change, float | None]:
    """Compare exact fractions. Do not turn missing evidence into a zero."""
    if baseline is None or candidate is None:
        return Change.INSUFFICIENT, None
    if baseline.unit != candidate.unit:
        return Change.INCOMPATIBLE, None
    if baseline.unknown or candidate.unknown:
        return Change.INSUFFICIENT, None
    if not baseline.denominator or not candidate.denominator:
        if not (
            baseline.denominator
            or candidate.denominator
            or baseline.not_triggered
            or candidate.not_triggered
        ):
            return Change.NOT_APPLICABLE, None
        return Change.INSUFFICIENT, None

    difference = Fraction(candidate.numerator, candidate.denominator) - Fraction(
        baseline.numerator, baseline.denominator
    )
    if not difference:
        return Change.UNCHANGED, 0.0
    if name in ("scenario_trigger", MetricName.SCENARIO_TRIGGER_RATE):
        return Change.CHANGED, float(difference)
    better = (difference < 0) if name in _LOWER_IS_BETTER else (difference > 0)
    return (Change.IMPROVED if better else Change.REGRESSED), float(difference)
