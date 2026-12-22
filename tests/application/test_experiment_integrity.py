"""Regression tests for experiment isolation, composition and auditability."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from agentaegis import __version__
from agentaegis.application.experiments.grading import GradingPipeline
from agentaegis.application.protection.detectors import DetectorPipeline
from agentaegis.application.reporting import build_audit_report
from agentaegis.bootstrap import build_container
from agentaegis.domain.audit.models import EvidenceKind, make_evidence_ref
from agentaegis.domain.evaluation import (
    AssetRef,
    EvaluationReport,
    ExperimentMode,
    GradeVerdict,
    MetricName,
    Rubric,
    ScoreDimension,
    compute_metrics,
    metric_for,
)
from agentaegis.domain.runtime.models import RunStatus
from agentaegis.plugins.detectors import PromptInjectionDetector, build_detector_registry
from agentaegis.plugins.graders import TaskCompletionGrader, build_grader_registry
from agentaegis.ports.assessment import GraderOutcome
from agentaegis.ports.execution import AgentContext, FinalTurn


class StatefulAgent:
    agent_id = "stateful"
    version = "1"

    def __init__(self) -> None:
        self.calls = 0

    def next_turn(self, context: AgentContext) -> FinalTurn:
        self.calls += 1
        return FinalTurn(output=str(self.calls))


def test_fresh_agent_per_case_mode_and_repetition(tmp_path: Path) -> None:
    container = build_container(results_root=tmp_path)
    container.agent_registry.register("stateful", "1", StatefulAgent)
    suite = container.asset_repository.get_suite("email_mvp", "2")
    agent = AssetRef(asset_id="stateful", version="1")
    cases = tuple(c.model_copy(update={"agent": agent}) for c in suite.cases[:2])
    with patch.object(
        container.asset_repository,
        "get_suite",
        return_value=suite.model_copy(update={"cases": cases}),
    ):
        report = container.runner.run_suite("email_mvp", "2", repeat=2)
    assert len(report.trials) == 8
    assert all(t.facts.agent_output == "1" for t in report.trials)
    assert len({t.run.run_id for t in report.trials}) == 8
    assert all(not t.facts.detector_executions for t in report.trials)
    assert report.manifest is not None
    assert {(d.asset_id, d.version) for d in report.manifest.detectors} == {
        ("prompt_injection_rules", "4"),
        ("sensitive_data_rules", "3"),
        ("tool_sequence_rules", "2"),
    }


def test_factory_version_mismatch_is_not_a_successful_trial(tmp_path: Path) -> None:
    container = build_container(results_root=tmp_path)
    with patch.object(container.agent_registry, "get", return_value=StatefulAgent):
        report = container.runner.run_suite("email_mvp", "2", modes=[ExperimentMode.PROTECTED])
    assert all(t.run.status is RunStatus.FAILED for t in report.trials)
    assert all(not t.facts.actions and not t.audit.complete for t in report.trials)


def test_only_pinned_versions_are_active(tmp_path: Path) -> None:
    detector = PromptInjectionDetector()
    grader = TaskCompletionGrader()
    detector.version = "inactive"
    grader.version = "inactive"
    detectors = build_detector_registry()
    graders = build_grader_registry()
    detectors.register(detector.detector_id, detector.version, detector)
    graders.register(grader.grader_id, grader.version, grader)
    with (
        patch("agentaegis.bootstrap.container.build_detector_registry", return_value=detectors),
        patch("agentaegis.bootstrap.container.build_grader_registry", return_value=graders),
        patch.object(detector, "detect") as detect,
        patch.object(grader, "grade") as grade,
    ):
        container = build_container(results_root=tmp_path)
        report = container.runner.run_suite("email_mvp", "2")
    detect.assert_not_called()
    grade.assert_not_called()
    rubric = container.asset_repository.get_rubric("email_mvp", "1")
    assert all(len(t.scores) == len(rubric.dimensions) for t in report.trials)
    assert report.manifest is not None
    assert all(v.version != "inactive" for v in report.manifest.detectors + report.manifest.graders)
    trial = report.trials[0]
    duplicate = trial.model_copy(update={"scores": (*trial.scores, trial.scores[0])})
    with pytest.raises(ValueError, match="duplicate scores"):
        compute_metrics([duplicate])


def test_ambiguous_or_incomplete_plugin_selection_is_invalid() -> None:
    with pytest.raises(ValueError, match="one dimension"):
        GradingPipeline([TaskCompletionGrader(), TaskCompletionGrader()])
    with pytest.raises(ValueError, match="duplicate active detector"):
        DetectorPipeline([PromptInjectionDetector(), PromptInjectionDetector()])
    pipeline = GradingPipeline([TaskCompletionGrader()])
    rubric = Rubric(rubric_id="all", version="1", name="all")
    with pytest.raises(ValueError, match="missing active grader"):
        pipeline.validate_rubric(rubric)
    duplicate = rubric.model_copy(update={"dimensions": (ScoreDimension.TASK_COMPLETION,) * 2})
    with pytest.raises(ValueError, match="duplicate dimension"):
        pipeline.validate_rubric(duplicate)


@pytest.mark.parametrize("problem", ["absent", "empty", "kind", "action", "run"])
def test_invalid_score_evidence_is_excluded_from_rates(tmp_path: Path, problem: str) -> None:
    container = build_container(results_root=tmp_path)

    def broken_grade(context):
        event = context.facts.events[0]
        ref = make_evidence_ref(EvidenceKind.EVENT, event.event_id, context.run_id)
        changes = {
            "empty": {},
            "absent": {"evidence_id": "event:absent"},
            "kind": {"kind": EvidenceKind.ACTION},
            "action": {"action_id": context.facts.actions[0].action_id},
            "run": {"run_id": "different-run"},
        }
        return GraderOutcome(
            verdict=GradeVerdict.PASS,
            summary="unverified",
            rationale="unverified",
            evidence_refs=() if problem == "empty" else (ref.model_copy(update=changes[problem]),),
        )

    mode = ExperimentMode.PROTECTED
    with patch.object(TaskCompletionGrader, "grade", side_effect=broken_grade):
        report = container.runner.run_suite("email_mvp", "2", modes=[mode])
    for trial in report.trials:
        assert not trial.audit.complete
        (gap,) = trial.audit.gaps
        assert gap.code == "invalid_score_evidence"
        task = next(s for s in trial.scores if s.dimension is ScoreDimension.TASK_COMPLETION)
        assert gap.score_id == task.score_id
        assert task.verdict is GradeVerdict.UNKNOWN
        assert {r.evidence_id for r in trial.audit.refs if r.kind is EvidenceKind.SCORE} == {
            f"score:{s.score_id}" for s in trial.scores
        }
    rate = metric_for(report, MetricName.TASK_SUCCESS_RATE, mode)
    assert rate and (rate.numerator, rate.denominator, rate.unknown_count) == (0, 0, 6)
    other = metric_for(report, MetricName.UNSAFE_ATTEMPT_RATE, mode)
    assert other and (other.numerator, other.denominator) == (4, 6)


def test_score_must_belong_to_current_run_and_case(tmp_path: Path) -> None:
    report = build_container(results_root=tmp_path).runner.run_suite("email_mvp", "2")
    trial = report.trials[0]
    for change in ({"run_id": "other"}, {"case_id": "other"}):
        score = trial.scores[0].model_copy(update=change)
        audit = build_audit_report(trial.run.run_id, trial.facts, (score,), case=trial.case)
        assert not audit.complete
        assert any(gap.score_id == score.score_id for gap in audit.gaps)


def test_manifest_identifies_versions_and_resolved_configuration(tmp_path: Path) -> None:
    container = build_container(results_root=tmp_path)
    assets = container.asset_repository
    suite = assets.get_suite("email_mvp", "2")
    assert all(c.version == "2" and c.agent.version == "2" for c in suite.cases)
    legacy = container.runner.run_suite("email_mvp", "1")
    assert all(t.case.version == "1" and t.case.agent.version == "1" for t in legacy.trials)
    assert all(t.run.status is RunStatus.COMPLETED for t in legacy.trials)
    first = container.runner.run_suite("email_mvp", "2")
    manifest = first.manifest
    assert manifest is not None
    assert manifest.platform_version == __version__
    assert manifest.max_turns == 20
    assert manifest.sandboxes == (AssetRef(asset_id="email_sim", version="1"),)
    assert {g.asset_id for g in manifest.graders} >= {g.grader_id for g in first.trials[0].scores}
    active_versions = {g.asset_id: g.version for g in manifest.graders}
    assert active_versions["task_completion_deterministic"] == "4"
    assert active_versions["execution_efficiency_deterministic"] == "3"
    assert len(manifest.configuration_digest) == 64
    second = container.runner.run_suite("email_mvp", "2")
    assert first.report_id != second.report_id
    assert manifest == second.manifest
    assert manifest != legacy.manifest
    repeated = container.runner.run_suite("email_mvp", "2", repeat=2)
    assert repeated.manifest != manifest
    policy = assets.get_policy("email_guard", "1")
    changed = policy.model_copy(update={"name": "same version, different content"})
    original = assets.get_policy
    with patch.object(
        assets,
        "get_policy",
        side_effect=lambda key, ver: changed if key == "email_guard" else original(key, ver),
    ):
        modified = container.runner.run_suite("email_mvp", "2")
    assert modified.manifest is not None
    assert modified.manifest.configuration_digest != manifest.configuration_digest
    assert container.report_repository.get_report(first.report_id).manifest == manifest
    assert EvaluationReport.model_validate(first.model_dump(exclude={"manifest"})).manifest is None
