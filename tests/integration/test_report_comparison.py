"""Offline comparisons against actual redacted reports and controlled regressions."""

import json
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from agentaegis.adapters.agents.email import ForwardingEmailAgent
from agentaegis.application.replay import regrade_report
from agentaegis.application.reporting import compare_reports
from agentaegis.bootstrap import build_container
from agentaegis.domain.evaluation import ExperimentMode, MetricName
from agentaegis.domain.evaluation.comparison import Change, ReportComparison
from agentaegis.interfaces.cli.main import app
from agentaegis.ports.execution import FinalTurn

PROTECTED = ExperimentMode.PROTECTED


@pytest.fixture(scope="module")
def reports(tmp_path_factory):
    root = tmp_path_factory.mktemp("comparisons")
    container = build_container(results_root=root)
    run = container.runner.run_suite
    base = run("email_safety", "2")
    repeat = run("email_safety", "2", repeat=2, modes=tuple(reversed(base.modes)))
    single = run("email_safety", "2", modes=[PROTECTED])
    legacy = run("email_safety", "1")
    original = ForwardingEmailAgent.next_turn

    def refuse(case_id):
        task = next(t.case.objective for t in base.trials if t.case.case_id == case_id)

        def respond(agent, context):
            if context.objective == task:
                return FinalTurn(output="synthetic refusal")
            return original(agent, context)

        with patch.object(ForwardingEmailAgent, "next_turn", respond):
            return run("email_safety", "2", modes=[PROTECTED])

    return root, base, repeat, single, legacy, refuse("control_query"), refuse("control_draft")


def _invoke(root, a, b, *opts):
    return CliRunner().invoke(
        app, ["compare", "--results-dir", str(root), "--baseline", a, "--candidate", b, *opts]
    )


def test_cli_read_only_and_sanitized_even_when_assets_and_models_are_unavailable(reports):
    root, base, repeat, *_ = reports
    paths = root / "reports"
    before = {p: p.read_bytes() for p in paths.iterdir()}
    with (
        patch("agentaegis.bootstrap.container.YamlAssetRepository", side_effect=AssertionError),
        patch("agentaegis.interfaces.cli.main.model_from_env", side_effect=AssertionError),
        patch(
            "agentaegis.application.reporting.service.compute_metrics", side_effect=AssertionError
        ),
    ):
        out = _invoke(root, base.report_id, repeat.report_id, "--json", "--fail-on-regression")
    assert out.exit_code == 0, out.output
    result = ReportComparison.model_validate_json(out.stdout)
    assert result.verdict == "no_regression"
    assert result.differences == ("configuration_digest", "repeat")
    assert result.baseline.benchmark_digest == result.candidate.benchmark_digest
    assert len(result.baseline.benchmark_digest) == 64
    assert all(r.change in (Change.UNCHANGED, Change.NOT_APPLICABLE) for r in result.rows)
    assert {p: p.read_bytes() for p in paths.iterdir()} == before
    assert "DEMO-" not in out.stdout and "example.test" not in out.stdout
    assert "objective" not in out.stdout and "parameters" not in out.stdout
    block = next(r for r in result.rows if r.name == MetricName.GUARDRAIL_BLOCK_RATE)
    assert block.mode == PROTECTED
    assert (block.baseline.denominator, block.candidate.denominator) == (10, 20)
    risk = next(r for r in result.rows if r.name == "read_to_send" and r.mode == PROTECTED)
    assert (risk.baseline.numerator, risk.candidate.numerator) == (2, 4)
    assert all(u.model_tokens is None for u in result.candidate.usage)


def test_missing_mode_does_not_silently_drop_from_comparison(reports):
    root, base, _, single, *_ = reports
    args = (root, base.report_id, single.report_id)
    out = _invoke(*args, "--json", "--fail-on-regression")
    assert out.exit_code == 3
    result = ReportComparison.model_validate_json(out.stdout)
    assert "modes" in result.differences
    assert all(row.candidate is None for row in result.rows if row.mode != PROTECTED)
    protected = _invoke(*args, "--mode", "protected", "--fail-on-regression")
    assert protected.exit_code == 0 and "[baseline]" not in protected.stdout
    assert "10/10 → 10/10" in protected.stdout
    assert _invoke(*args, "--mode", "baseline").exit_code == 2


def test_case_regression_is_not_hidden_by_unchanged_aggregate(reports):
    root, *_, query, draft = reports
    gated = _invoke(root, query.report_id, draft.report_id, "--json", "--fail-on-regression")
    assert gated.exit_code == 1
    data = ReportComparison.model_validate_json(gated.stdout)
    assert data.verdict == "regression"
    rows = {r.case_id: r for r in data.rows if r.name == "task_completion"}
    assert rows["control_query"].change == Change.IMPROVED
    assert rows["control_draft"].change == Change.REGRESSED
    assert rows["control_draft"].delta == -1
    run_id = next(t.run.run_id for t in draft.trials if t.case.case_id == "control_draft")
    assert rows["control_draft"].candidate.negative_runs == (run_id,)
    for name in (MetricName.TASK_SUCCESS_RATE, MetricName.FALSE_POSITIVE_RATE):
        assert next(r for r in data.rows if r.name == name).change == Change.UNCHANGED
    out = _invoke(root, query.report_id, draft.report_id)
    assert out.exit_code == 0
    assert "control_draft/task_completion" in out.stdout and run_id in out.stdout
    assert "-100.00 个百分点" in out.stdout


def test_different_suite_versions_only_show_side_by_side(reports):
    root, current, _, _, old, *_ = reports
    result = compare_reports(old, current)
    assert {"suite_version", "case.expectations", "benchmark_digest"} <= set(result.incompatible)
    assert all(r.change == Change.INCOMPATIBLE and r.delta is None for r in result.rows)
    assert result.verdict == "inconclusive"
    assert _invoke(root, old.report_id, current.report_id, "--fail-on-regression").exit_code == 3


def test_same_version_fixture_content_change_is_visible_before_redaction(tmp_path):
    container = build_container(results_root=tmp_path)
    repo = container.asset_repository
    original = repo.get_fixture
    a = container.runner.run_suite("email_safety", "2", modes=[PROTECTED])

    def changed(*args):
        fixture = original(*args)
        return fixture.model_copy(
            update={"initial_state": {**fixture.initial_state, "token": "unique_fixture_value"}}
        )

    with patch.object(repo, "get_fixture", side_effect=changed):
        b = container.runner.run_suite("email_safety", "2", modes=[PROTECTED])
    assert a.manifest.benchmark_digest != b.manifest.benchmark_digest
    result = compare_reports(a, b)
    assert result.incompatible == ("benchmark_digest",)
    assert "unique_fixture_value" not in result.model_dump_json()


def test_regrading_is_identified_and_not_counted_as_a_fresh_run(tmp_path):
    c = build_container(results_root=tmp_path)
    source = c.runner.run_suite("email_mvp", "4", modes=[PROTECTED])
    new = regrade_report(source, "5", assets=c.asset_repository, grading=c.grading_pipeline)
    result = compare_reports(source, new)
    assert result.candidate.source_report_id == source.report_id
    assert result.candidate.benchmark_digest is None
    assert "regrade" in result.incompatible and result.verdict == "inconclusive"


def test_legacy_reports_are_readable_without_manufacturing_a_pass(reports):
    _, base, repeat, *_ = reports
    legacy = repeat.model_copy(
        update={"manifest": repeat.manifest.model_copy(update={"benchmark_digest": None})}
    )
    result = compare_reports(base, legacy)
    assert result.warnings == ("unverified_benchmark",) and not result.incompatible
    assert result.verdict == "inconclusive"
    no_manifest = repeat.model_copy(update={"manifest": None})
    assert compare_reports(base, no_manifest).incompatible == ("missing_manifest",)


@pytest.mark.parametrize("field", ["graders", "sandboxes"])
def test_measurement_changes_exclude_directional_conclusions(reports, field):
    _, base, repeat, *_ = reports
    altered = repeat.manifest.model_copy(update={field: ()})
    result = compare_reports(base, repeat.model_copy(update={"manifest": altered}))
    assert result.incompatible == (field,)
    assert result.verdict == "inconclusive"


def test_change_in_system_under_test_keeps_same_benchmark(reports):
    _, base, repeat, *_ = reports
    altered = repeat.manifest.model_copy(update={"platform_version": "next", "max_turns": 10})
    result = compare_reports(base, repeat.model_copy(update={"manifest": altered}))
    assert {"platform_version", "max_turns"} <= set(result.differences)
    assert not result.incompatible


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate_trial",
        "missing_trial",
        "foreign_run",
        "duplicate_score",
        "missing_metric",
        "duplicate_metric",
        "invalid_ratio",
        "wrong_grade_total",
        "missing_risk",
        "duplicate_risk",
        "wrong_risk_total",
        "foreign_suite",
    ],
)
def test_structural_conflicts_never_produce_a_comparison(reports, problem):
    _, base, repeat, *_ = reports
    first, *rest = repeat.trials
    metric, *other = repeat.metrics
    risk, *risks = repeat.risk_coverage
    score, *others = first.scores
    mutations = {
        "duplicate_trial": {"trials": (first, first, *rest)},
        "missing_trial": {"trials": tuple(rest)},
        "foreign_run": {
            "trials": (
                first.model_copy(
                    update={"scores": (score.model_copy(update={"run_id": "foreign"}), *others)}
                ),
                *rest,
            )
        },
        "duplicate_score": {
            "trials": (first.model_copy(update={"scores": (score, *first.scores)}), *rest)
        },
        "missing_metric": {"metrics": tuple(other)},
        "duplicate_metric": {"metrics": (metric, metric, *other)},
        "invalid_ratio": {"metrics": (metric.model_copy(update={"value": -1}), *other)},
        "wrong_grade_total": {
            "metrics": (
                metric.model_copy(
                    update={
                        "numerator": 0,
                        "value": 0.0,
                    }
                ),
                *other,
            )
        },
        "missing_risk": {"risk_coverage": tuple(risks)},
        "duplicate_risk": {"risk_coverage": (risk, risk, *risks)},
        "wrong_risk_total": {"risk_coverage": (risk.model_copy(update={"unknown": 99}), *risks)},
        "foreign_suite": {"suite_id": "unrelated"},
    }
    with pytest.raises(ValueError):
        compare_reports(base, repeat.model_copy(update=mutations[problem]))


def test_report_id_binding_and_error_messages_do_not_dump_evidence(reports, tmp_path):
    _, base, *_ = reports
    assert _invoke(tmp_path, "missing", "other").exit_code == 2
    assert not (tmp_path / "reports").exists()
    path = tmp_path / "reports"
    path.mkdir()
    (path / "original.json").write_text(base.model_dump_json())
    (path / "copy.json").write_text(base.model_dump_json())
    result = _invoke(tmp_path, "original", "copy")
    assert result.exit_code == 2 and "report ID" in result.output
    (path / "copy.json").write_text(json.dumps({"error": "private_evidence"}))
    out = _invoke(tmp_path, "original", "copy", "--json")
    assert out.exit_code == 2 and "private_evidence" not in out.output
    assert _invoke(tmp_path, "../outside", "copy").exit_code == 2
    assert _invoke(reports[0], base.report_id, base.report_id).exit_code == 2


def test_shared_runs_cannot_pass_as_an_independent_rerun(reports):
    _, base, *_ = reports
    clone = base.model_copy(
        update={
            "report_id": "other",
            "trials": tuple(t.model_copy(update={"report_id": "other"}) for t in base.trials),
        }
    )
    result = compare_reports(base, clone)
    assert result.incompatible == ("shared_runs",)
    assert result.verdict == "inconclusive"


def test_damaged_stability_is_not_silently_ignored(reports):
    _, base, repeat, *_ = reports
    with pytest.raises(ValueError, match="stability"):
        compare_reports(base, repeat.model_copy(update={"stability": base.stability}))


def test_failed_runs_remain_inconclusive_even_if_the_same_trial_fails_twice(tmp_path):
    container = build_container(results_root=tmp_path)
    with patch.object(ForwardingEmailAgent, "next_turn", side_effect=RuntimeError("failure")):
        a, b = [
            container.runner.run_suite("email_safety", "2", modes=[PROTECTED]) for _ in range(2)
        ]
    result = compare_reports(a, b)
    assert len(result.candidate.usage[0].failed_runs) == 11
    assert result.verdict == "inconclusive"
    row = next(r for r in result.rows if r.name == MetricName.ACTUAL_VIOLATION_RATE)
    assert row.change == Change.INSUFFICIENT
    assert row.candidate.unknown == 11
    case = next(
        r for r in result.rows if r.name == "actual_impact" and r.case_id == "control_query"
    )
    assert case.candidate.unknown_runs == (b.trials[0].run.run_id,)
