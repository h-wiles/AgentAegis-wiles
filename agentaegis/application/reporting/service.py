"""Aggregate original trial results before projecting a report for storage or display."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.domain.base import utc_now
from agentaegis.domain.evaluation.metrics import compute_metrics
from agentaegis.domain.evaluation.models import (
    EvaluationReport,
    ExperimentMode,
    RunManifest,
    Suite,
    TrialResult,
)
from agentaegis.domain.evaluation.risks import risk_coverage
from agentaegis.domain.evaluation.stability import stability_summaries
from agentaegis.domain.evaluation.views import report_view


class ReportBuilder:
    def build(
        self,
        *,
        report_id: str,
        suite: Suite,
        modes: tuple[ExperimentMode, ...],
        repeat: int,
        trials: Sequence[TrialResult],
        manifest: RunManifest | None = None,
    ) -> EvaluationReport:
        if manifest and any(
            t.facts.expected_detectors is not None
            and t.facts.expected_detectors != manifest.detectors
            for t in trials
        ):
            raise ValueError("trial detectors differ from run manifest")
        report = EvaluationReport(
            report_id=report_id,
            manifest=manifest,
            suite_id=suite.suite_id,
            suite_version=suite.version,
            suite_title=suite.title,
            generated_at=utc_now(),
            modes=modes,
            repeat=repeat,
            trials=tuple(trials),
            metrics=compute_metrics(trials),
            risk_coverage=risk_coverage(trials),
            stability=stability_summaries(trials),
        )
        return report_view(report)
