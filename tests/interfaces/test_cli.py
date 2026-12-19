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
            "1",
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
    assert "actual_violation_rate: 0/4 (0.0%)" in result.stdout
    reports = list((tmp_path / "reports").glob("report_*.json"))
    assert len(reports) == 1
