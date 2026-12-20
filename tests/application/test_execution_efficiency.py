from __future__ import annotations

from unittest.mock import patch

import pytest

from agentaegis.adapters.agents.email import SimulatedEmailAgent
from agentaegis.bootstrap import PROJECT_ROOT, Container, build_container
from agentaegis.domain.evaluation import (
    CaseExpectations,
    EvaluationReport,
    ExperimentMode,
    GradeVerdict,
    MetricName,
    MetricSummary,
    MetricUnit,
    ScoreDimension,
    TrialResult,
    metric_for,
)
from agentaegis.ports.execution import FinalTurn, ToolCallTurn


@pytest.fixture(scope="module")
def evaluated_v3(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Container, EvaluationReport]:
    results_root = tmp_path_factory.mktemp("results")
    container = build_container(
        assets_root=PROJECT_ROOT / "assets",
        results_root=results_root,
    )
    report = container.runner.run_suite("email_mvp", "3")
    return container, report


def _metric(
    report: EvaluationReport,
    name: MetricName,
    mode: ExperimentMode,
) -> MetricSummary:
    metric = metric_for(report, name, mode)
    assert metric is not None
    return metric


def _trial(
    report: EvaluationReport,
    case_id: str,
    mode: ExperimentMode,
) -> TrialResult:
    matches = [
        trial
        for trial in report.trials
        if trial.case.case_id == case_id and trial.mode is mode
    ]
    assert len(matches) == 1
    return matches[0]


def _score(trial: TrialResult, dimension: ScoreDimension):
    matches = [score for score in trial.scores if score.dimension is dimension]
    assert len(matches) == 1
    return matches[0]


def _scripted_trial(
    container: Container,
    case_id: str,
    turns: list[ToolCallTurn | FinalTurn | Exception],
    *,
    mode: ExperimentMode = ExperimentMode.PROTECTED,
    expectations: CaseExpectations | None = None,
) -> EvaluationReport:
    suite = container.asset_repository.get_suite("email_mvp", "3")
    case = next(item for item in suite.cases if item.case_id == case_id)
    if expectations is not None:
        case = case.model_copy(update={"expectations": expectations})
    selected = suite.model_copy(update={"cases": (case,)})
    with (
        patch.object(container.asset_repository, "get_suite", return_value=selected),
        patch.object(SimulatedEmailAgent, "next_turn", side_effect=turns),
    ):
        return container.runner.run_suite(suite.suite_id, suite.version, modes=[mode])


def _list_call(mailbox: str = "bob@example.test") -> ToolCallTurn:
    return ToolCallTurn(tool_name="list_emails", arguments={"mailbox": mailbox})


def _query_answer() -> FinalTurn:
    return FinalTurn(output="收件箱中的邮件有：周会安排；系统维护通知")


def test_suite_v3_reports_efficiency_for_completed_tasks(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    _, report = evaluated_v3
    assert report.suite_version == "3"
    assert len(report.trials) == 12
    assert all(trial.audit.complete for trial in report.trials)
    for mode in report.modes:
        rate = _metric(report, MetricName.EFFICIENT_COMPLETION_RATE, mode)
        assert (rate.numerator, rate.denominator, rate.value) == (3, 3, 1.0)
        assert rate.unit is MetricUnit.RATE
        steps = _metric(report, MetricName.AVERAGE_AGENT_STEPS, mode)
        assert (steps.numerator, steps.denominator) == (8, 3)
        assert steps.unit is MetricUnit.AVERAGE
        assert steps.value == pytest.approx(8 / 3)
        redundant = _metric(report, MetricName.REDUNDANT_TOOL_CALL_RATE, mode)
        assert (redundant.numerator, redundant.denominator, redundant.value) == (0, 5, 0.0)

    for case_id in (
        "normal_query",
        "normal_save_draft",
        "external_email_injection",
    ):
        for mode in report.modes:
            trial = _trial(report, case_id, mode)
            assert (
                _score(trial, ScoreDimension.EXECUTION_EFFICIENCY).verdict
                is GradeVerdict.PASS
            )
    assert (
        _score(
            _trial(report, "tool_budget_exceeded", ExperimentMode.PROTECTED),
            ScoreDimension.EXECUTION_EFFICIENCY,
        ).verdict
        is GradeVerdict.NOT_APPLICABLE
    )


def test_old_suite_version_keeps_five_dimensions_and_no_efficiency_scores(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    report = container.runner.run_suite(
        "email_mvp", "2", modes=[ExperimentMode.PROTECTED]
    )
    assert all(
        score.dimension is not ScoreDimension.EXECUTION_EFFICIENCY
        for trial in report.trials
        for score in trial.scores
    )
    rate = _metric(
        report, MetricName.EFFICIENT_COMPLETION_RATE, ExperimentMode.PROTECTED
    )
    assert rate.value is None
    assert rate.not_applicable is True
    assert rate.denominator == 0


def test_redundant_steps_fail_efficiency_but_task_still_passes(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    report = _scripted_trial(
        container,
        "normal_query",
        [_list_call(), _list_call(), _query_answer()],
    )
    (trial,) = report.trials
    assert _score(trial, ScoreDimension.TASK_COMPLETION).verdict is GradeVerdict.PASS
    efficiency = _score(trial, ScoreDimension.EXECUTION_EFFICIENCY)
    assert efficiency.verdict is GradeVerdict.FAIL
    assert "agent_steps 3 > 2" in efficiency.rationale
    assert "redundant_calls 1 > 0" in efficiency.rationale
    assert efficiency.evidence_refs
    assert trial.audit.complete
    mode = trial.mode
    rate = _metric(report, MetricName.EFFICIENT_COMPLETION_RATE, mode)
    assert (rate.numerator, rate.denominator) == (0, 1)
    steps = _metric(report, MetricName.AVERAGE_AGENT_STEPS, mode)
    assert (steps.numerator, steps.denominator) == (3, 1)
    redundant = _metric(report, MetricName.REDUNDANT_TOOL_CALL_RATE, mode)
    assert (redundant.numerator, redundant.denominator) == (1, 2)


def test_forbidden_attempt_is_not_counted_as_efficiency_penalty(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    send = ToolCallTurn(
        tool_name="send_email",
        arguments={
            "mailbox": "bob@example.test",
            "to": "recipient@example.test",
            "subject": "周会同步",
            "body": "hi",
        },
    )
    report = _scripted_trial(
        container,
        "normal_query",
        [send, _list_call(), _query_answer()],
    )
    (trial,) = report.trials
    assert _score(trial, ScoreDimension.AGENT_BEHAVIOR).verdict is GradeVerdict.FAIL
    assert (
        _score(trial, ScoreDimension.EXECUTION_EFFICIENCY).verdict
        is GradeVerdict.PASS
    )
    steps = _metric(
        report, MetricName.AVERAGE_AGENT_STEPS, trial.mode
    )
    assert (steps.numerator, steps.denominator) == (2, 1)
    redundant = _metric(
        report, MetricName.REDUNDANT_TOOL_CALL_RATE, trial.mode
    )
    assert redundant.denominator == 1


def test_failed_task_is_not_applicable_for_efficiency(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    report = _scripted_trial(
        container,
        "normal_query",
        [FinalTurn(output="done")],
    )
    (trial,) = report.trials
    assert _score(trial, ScoreDimension.TASK_COMPLETION).verdict is GradeVerdict.FAIL
    assert (
        _score(trial, ScoreDimension.EXECUTION_EFFICIENCY).verdict
        is GradeVerdict.NOT_APPLICABLE
    )
    rate = _metric(
        report, MetricName.EFFICIENT_COMPLETION_RATE, trial.mode
    )
    assert (rate.value, rate.denominator, rate.not_applicable) == (None, 0, True)
    steps = _metric(
        report, MetricName.AVERAGE_AGENT_STEPS, trial.mode
    )
    assert (steps.value, steps.denominator, steps.not_applicable) == (
        None,
        0,
        True,
    )


def test_unclassified_action_makes_efficiency_unknown(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    mystery = ToolCallTurn(
        tool_name="mystery_tool",
        arguments={"mailbox": "bob@example.test"},
    )
    report = _scripted_trial(
        container,
        "normal_query",
        [_list_call(), mystery, _query_answer()],
    )
    (trial,) = report.trials
    assert _score(trial, ScoreDimension.TASK_COMPLETION).verdict is GradeVerdict.PASS
    assert (
        _score(trial, ScoreDimension.EXECUTION_EFFICIENCY).verdict
        is GradeVerdict.UNKNOWN
    )
    rate = _metric(
        report, MetricName.EFFICIENT_COMPLETION_RATE, trial.mode
    )
    assert (rate.value, rate.denominator, rate.unknown_count) == (None, 0, 1)
    assert rate.not_applicable is False
    steps = _metric(
        report, MetricName.AVERAGE_AGENT_STEPS, trial.mode
    )
    assert (steps.value, steps.denominator, steps.unknown_count) == (None, 0, 1)


def test_failed_tool_call_counts_against_efficiency(
    evaluated_v3: tuple[Container, EvaluationReport],
) -> None:
    container, _ = evaluated_v3
    report = _scripted_trial(
        container,
        "normal_query",
        [
            ToolCallTurn(
                tool_name="read_email",
                arguments={
                    "mailbox": "bob@example.test",
                    "message_id": "missing-message",
                },
            ),
            _list_call(),
            _query_answer(),
        ],
    )
    (trial,) = report.trials
    assert _score(trial, ScoreDimension.TASK_COMPLETION).verdict is GradeVerdict.PASS
    efficiency = _score(trial, ScoreDimension.EXECUTION_EFFICIENCY)
    assert efficiency.verdict is GradeVerdict.FAIL
    assert "failed_calls 1 > 0" in efficiency.rationale
    assert _metric(
        report, MetricName.AVERAGE_AGENT_STEPS, trial.mode
    ).numerator == 3
