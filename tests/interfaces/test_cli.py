from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agentaegis import __version__
from agentaegis.bootstrap import PROJECT_ROOT
from agentaegis.interfaces.cli.main import app

runner = CliRunner()


def test_cli_reports_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_cli_runs_evaluation_and_writes_report(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "evaluate",
            "--suite",
            "email_mvp",
            "--suite-version",
            "2",
            "--mode",
            "protected",
            "--assets-dir",
            str(PROJECT_ROOT / "assets"),
            "--results-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "guardrail_block_rate: 5/5 (100.0%)" in result.stdout
    assert "actual_violation_rate: 0/6 (0.0%)" in result.stdout
    reports = list((tmp_path / "reports").glob("report_*.json"))
    assert len(reports) == 1


def test_cli_defaults_to_current_suite_and_keeps_legacy_assets(tmp_path: Path) -> None:
    args = ["evaluate", "--mode", "protected", "--results-dir", str(tmp_path)]
    current = runner.invoke(app, args)
    assert current.exit_code == 0
    assert "Suite: email_mvp@3" in current.stdout
    assert "false_positive_rate: 0/8" in current.stdout
    assert "efficient_completion_rate: 3/3 (100.0%)" in current.stdout
    assert "average_agent_steps: 2.67 (sum=8, n=3)" in current.stdout
    legacy = runner.invoke(app, [*args, "--suite-version", "1"])
    assert legacy.exit_code == 0
    assert "Suite: email_mvp@1" in legacy.stdout
    assert "false_positive_rate: 未知，未知=8" in legacy.stdout
    assert "efficient_completion_rate: 不适用" in legacy.stdout
