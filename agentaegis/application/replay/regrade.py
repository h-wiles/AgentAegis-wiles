"""Pair old and new grades by run ID, without an agent, sandbox or tool gateway."""

from __future__ import annotations

import hashlib
import json

from agentaegis import __version__
from agentaegis.application.experiments.grading import GradingPipeline
from agentaegis.application.reporting.service import ReportBuilder
from agentaegis.domain.evaluation.models import EvaluationReport, new_report_id
from agentaegis.domain.runtime.models import RedactedAction
from agentaegis.ports.storage import AssetRepository


def regrade_report(
    source: EvaluationReport,
    target_version: str,
    *,
    assets: AssetRepository,
    grading: GradingPipeline,
) -> EvaluationReport:
    if not source.manifest:
        raise ValueError("a versioned source manifest is required")
    suite = assets.get_suite(source.suite_id, target_version)
    cases = {c.case_id: c for c in suite.cases}
    if set(cases) != {trial.case.case_id for trial in source.trials}:
        raise ValueError("different case sets")
    for trial in source.trials:
        previous = trial.case
        case = cases[previous.case_id]
        if trial.is_redacted or any(isinstance(a, RedactedAction) for a in trial.facts.actions):
            raise ValueError("cannot regrade a redacted trial")
        if (case.objective, case.principal, case.fixture, case.policy) != (
            previous.objective,
            previous.principal,
            previous.fixture,
            previous.policy,
        ):
            raise ValueError("incompatible trial inputs")

    report_id = new_report_id()
    trials = []
    for trial in source.trials:
        case = cases[trial.case.case_id].model_copy(update={"agent": trial.case.agent})
        rubric = assets.get_rubric(case.rubric.asset_id, case.rubric.version)
        result = grading.assess(
            report_id=report_id,
            case=case,
            rubric=rubric,
            mode=trial.mode,
            repetition=trial.repetition,
            run=trial.run,
            facts=trial.facts.model_copy(
                update={"semantic_review": None, "expected_detectors": source.manifest.detectors}
            ),
            duration_ms=trial.duration_ms,
        )
        trials.append(result)
    settings = {
        # Regrading uses recorded facts, not newly resolved benchmark fixtures.
        "benchmark_digest": None,
        "source_report_id": source.report_id,
        "platform_version": __version__,
        "graders": grading.versions,
        "judge": grading.judge_profile,
    }
    manifest = source.manifest.model_copy(update=settings)
    canonical = json.dumps(
        [manifest.model_dump(mode="json"), suite.model_dump(mode="json")], sort_keys=True
    )
    return ReportBuilder().build(
        report_id=report_id,
        suite=suite,
        modes=source.modes,
        repeat=source.repeat,
        trials=trials,
        manifest=manifest.model_copy(
            update={
                "configuration_digest": hashlib.sha256(canonical.encode()).hexdigest(),
            }
        ),
    )
