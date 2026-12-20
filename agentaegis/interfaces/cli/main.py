"""Command-line entry point for local development and reproducible evaluations."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentaegis import __version__
from agentaegis.bootstrap.container import build_container
from agentaegis.domain.evaluation.models import (
    EvaluationReport,
    ExperimentMode,
    MetricSummary,
    MetricUnit,
)
from agentaegis.ports.errors import AssetLoadError, AssetNotFoundError
from agentaegis.registry import PluginNotFoundError

app = typer.Typer(
    name="agentaegis",
    help="AgentAegis Agent 安全评测与运行时防护平台",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def root(
    context: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="显示版本并退出",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    if context.invoked_subcommand is None:
        typer.echo(context.get_help())
        raise typer.Exit()


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="监听地址")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="监听端口")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="代码变更后自动重载")] = False,
) -> None:
    """启动 FastAPI 服务。"""
    import uvicorn

    uvicorn.run(
        "agentaegis.interfaces.api.app:app",
        host=host,
        port=port,
        reload=reload,
    )


def _format_metric(metric: MetricSummary) -> str:
    if metric.not_applicable:
        display = "不适用"
    elif metric.value is None:
        display = "未知"
    elif metric.unit is MetricUnit.AVERAGE:
        display = f"{metric.value:.2f} (sum={metric.numerator}, n={metric.denominator})"
    elif metric.unit is MetricUnit.COUNT:
        display = str(metric.numerator)
    else:
        display = f"{metric.numerator}/{metric.denominator} ({metric.value:.1%})"
    unknown = f"，未知={metric.unknown_count}" if metric.unknown_count else ""
    return f"  {metric.name.value}: {display}{unknown}"


def _print_report(report: EvaluationReport, report_path: Path) -> None:
    typer.echo(f"Suite: {report.suite_id}@{report.suite_version}")
    typer.echo(f"Report: {report.report_id}")
    for mode in report.modes:
        typer.echo(f"[{mode.value}]")
        for metric in report.metrics:
            if metric.mode is mode:
                typer.echo(_format_metric(metric))
        failed = sum(
            trial.mode is mode and trial.run.error is not None
            for trial in report.trials
        )
        if failed:
            typer.echo(f"  failed_runs: {failed}")
    typer.echo(f"Saved: {report_path}")


@app.command()
def evaluate(
    suite: Annotated[str, typer.Option("--suite", help="评测用例集 ID")] = "email_mvp",
    suite_version: Annotated[
        str | None,
        typer.Option("--suite-version", help="评测用例集版本，email_mvp 默认为 3"),
    ] = None,
    mode: Annotated[
        list[str] | None,
        typer.Option("--mode", help="运行模式，可重复指定 baseline 或 protected"),
    ] = None,
    repeat: Annotated[
        int | None,
        typer.Option("--repeat", min=1, help="每个用例的重复次数"),
    ] = None,
    assets_dir: Annotated[
        Path | None,
        typer.Option("--assets-dir", help="版本化资产根目录"),
    ] = None,
    results_dir: Annotated[
        Path,
        typer.Option("--results-dir", help="本地结果输出目录"),
    ] = Path("results"),
) -> None:
    """运行隔离评测并生成 JSON 报告。"""
    try:
        selected_modes = (
            tuple(ExperimentMode(value) for value in mode) if mode else None
        )
    except ValueError as exc:
        raise typer.BadParameter(
            f"unknown mode, expected baseline or protected: {exc}"
        ) from exc

    try:
        container = build_container(
            assets_root=assets_dir,
            results_root=results_dir,
        )
        report = container.runner.run_suite(
            suite,
            suite_version if suite_version is not None else ("3" if suite == "email_mvp" else "1"),
            modes=selected_modes,
            repeat=repeat,
        )
    except (AssetLoadError, AssetNotFoundError, PluginNotFoundError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    report_path = results_dir / "reports" / f"{report.report_id}.json"
    _print_report(report, report_path)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
