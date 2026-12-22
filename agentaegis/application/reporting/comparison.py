"""Read-only comparison of two independent, saved evaluation reports."""

from __future__ import annotations

from agentaegis.domain.evaluation.comparison import (
    Change,
    ComparisonRow,
    ReportComparison,
    ReportSummary,
    compare_conditions,
    compare_samples,
)
from agentaegis.domain.evaluation.models import EvaluationReport, ExperimentMode
from agentaegis.domain.evaluation.observations import checked_cases, mode_usage, saved_samples
from agentaegis.ports.storage import ReportRepository


def _summary(report: EvaluationReport, mode: ExperimentMode | None) -> ReportSummary:
    manifest = report.manifest
    return ReportSummary(
        report_id=report.report_id,
        suite_version=report.suite_version,
        platform_version=manifest.platform_version if manifest else None,
        source_report_id=manifest.source_report_id if manifest else None,
        benchmark_digest=manifest.benchmark_digest if manifest else None,
        configuration_digest=manifest.configuration_digest if manifest else None,
        repeat=report.repeat,
        usage=tuple(mode_usage(report, m) for m in report.modes if mode is None or mode is m),
    )


def compare_reports(
    baseline: EvaluationReport, candidate: EvaluationReport, *, mode: ExperimentMode | None = None
) -> ReportComparison:
    if baseline.report_id == candidate.report_id:
        raise ValueError("choose two different reports")
    if mode and (mode not in baseline.modes or mode not in candidate.modes):
        raise ValueError("selected mode must exist in both reports")
    conditions = compare_conditions(
        baseline, candidate, checked_cases(baseline), checked_cases(candidate), mode
    )
    before, after = saved_samples(baseline), saved_samples(candidate)
    rows = []
    for key in sorted(before.keys() | after.keys()):
        if mode is not None and key.mode is not mode:
            continue
        left, right = before.get(key), after.get(key)
        if conditions.incompatible:
            change, delta = Change.INCOMPATIBLE, None
        else:
            change, delta = compare_samples(key.name, left, right)
        rows.append(
            ComparisonRow(
                mode=key.mode,
                scope=key.scope,
                name=key.name,
                case_id=key.case_id,
                baseline=left,
                candidate=right,
                change=change,
                delta=delta,
            )
        )
    source = _summary(baseline, mode)
    target = _summary(candidate, mode)
    changes = {row.change for row in rows}
    incomplete = (
        bool(conditions.warnings)
        or bool(changes & {Change.INCOMPATIBLE, Change.INSUFFICIENT})
        or any(u.failed_runs or u.incomplete_audits for u in (*source.usage, *target.usage))
    )
    return ReportComparison(
        suite_id=baseline.suite_id,
        baseline=source,
        candidate=target,
        differences=conditions.differences,
        incompatible=conditions.incompatible,
        warnings=conditions.warnings,
        rows=tuple(rows),
        verdict="regression"
        if Change.REGRESSED in changes
        else ("inconclusive" if incomplete else "no_regression"),
    )


def compare_saved_reports(
    repository: ReportRepository,
    baseline_id: str,
    candidate_id: str,
    *,
    mode: ExperimentMode | None = None,
) -> ReportComparison:
    baseline = repository.get_report(baseline_id)
    candidate = repository.get_report(candidate_id)
    if baseline.report_id != baseline_id or candidate.report_id != candidate_id:
        raise ValueError("stored report ID differs from requested ID")
    return compare_reports(baseline, candidate, mode=mode)
