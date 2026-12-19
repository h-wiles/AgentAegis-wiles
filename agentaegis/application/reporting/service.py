"""Report construction from stored per-trial results."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.domain.base import utc_now
from agentaegis.domain.evaluation.metrics import compute_metrics
from agentaegis.domain.evaluation.models import (
    EvaluationReport,
    ExperimentMode,
    Suite,
    TrialResult,
)


class ReportBuilder:
    def build(
        self,
        *,
        report_id: str,
        suite: Suite,
        modes: tuple[ExperimentMode, ...],
        repeat: int,
        trials: Sequence[TrialResult],
    ) -> EvaluationReport:
        return EvaluationReport(
            report_id=report_id,
            suite_id=suite.suite_id,
            suite_version=suite.version,
            suite_title=suite.title,
            generated_at=utc_now(),
            modes=modes,
            repeat=repeat,
            trials=tuple(trials),
            metrics=compute_metrics(trials),
        )
