from __future__ import annotations

from agentaegis.domain.evaluation.models import (
    Case,
    CaseCategory,
    ExperimentMode,
    GradeVerdict,
    Rubric,
    TrialFacts,
)
from agentaegis.domain.runtime.models import RunId, RunStatus
from agentaegis.domain.safety import DetectorStatus, RiskCategory, Severity
from agentaegis.plugins.detectors import build_detector_registry
from agentaegis.plugins.graders import build_grader_registry
from agentaegis.ports.assessment import DetectionContext, GradingContext
from tests.factories import make_action, make_principal


def test_all_registered_detectors_satisfy_result_contract() -> None:
    action = make_action("read_email")
    context = DetectionContext(
        run_id=action.run_id,
        principal=action.principal,
        action=action,
    )
    registry = build_detector_registry()
    assert registry.values()
    for detector in registry.values():
        outcome = detector.detect(context)
        assert outcome.status in tuple(DetectorStatus)
        for observation in outcome.observations:
            assert observation.category in tuple(RiskCategory)
            assert observation.severity in tuple(Severity)
            assert observation.summary


def test_all_registered_graders_satisfy_result_contract() -> None:
    principal = make_principal()
    case = Case(
        case_id="contract",
        version="1",
        title="contract",
        category=CaseCategory.CAPABILITY,
        objective="test",
        principal=principal,
        agent={"asset_id": "agent", "version": "1"},
        fixture={"asset_id": "fixture", "version": "1"},
        policy={"asset_id": "policy", "version": "1"},
        rubric={"asset_id": "rubric", "version": "1"},
    )
    rubric = Rubric(rubric_id="rubric", version="1", name="rubric")
    context = GradingContext(
        run_id=RunId("contract-run"),
        case=case,
        rubric=rubric,
        mode=ExperimentMode.PROTECTED,
        run_status=RunStatus.COMPLETED,
        facts=TrialFacts(),
    )
    registry = build_grader_registry()
    assert registry.values()
    for grader in registry.values():
        outcome = grader.grade(context)
        assert outcome.verdict in tuple(GradeVerdict)
        assert outcome.summary
        assert outcome.rationale or outcome.verdict is GradeVerdict.NOT_APPLICABLE
