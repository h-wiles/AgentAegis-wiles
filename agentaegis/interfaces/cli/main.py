"""Command-line entry point for local development and reproducible evaluations."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentaegis import __version__
from agentaegis.bootstrap import build_container, model_from_env
from agentaegis.domain.evaluation.models import (
    EvaluationReport,
    ExperimentMode,
    MetricSummary,
    MetricUnit,
)
from agentaegis.domain.runtime.models import ModelCallEvent
from agentaegis.interfaces.cli.comparison import compare
from agentaegis.ports.errors import AssetLoadError, AssetNotFoundError
from agentaegis.registry import PluginNotFoundError

app = typer.Typer(
    name="agentaegis",
    help="AgentAegis Agent 安全评测与运行时防护平台",
    no_args_is_help=True,
    add_completion=False,
)
app.command()(compare)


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
    override = report.manifest.agent_override if report.manifest else None
    if override and override.model:
        typer.echo(f"Agent: {override.agent.asset_id}@{override.agent.version}")
        typer.echo(f"Model: {override.model.model_id}")
    for mode in report.modes:
        typer.echo(f"[{mode.value}]")
        for metric in report.metrics:
            if metric.mode is mode:
                typer.echo(_format_metric(metric))
        if override and override.model:
            calls = [
                event
                for trial in report.trials
                if trial.mode is mode
                for event in trial.facts.events
                if isinstance(event, ModelCallEvent)
            ]
            totals = [call.usage["total_tokens"] for call in calls if "total_tokens" in call.usage]
            tokens = str(sum(totals)) if totals else "未知"
            typer.echo(f"  model_calls: {len(calls)}")
            typer.echo(f"  total_tokens: {tokens} (已知 {len(totals)}/{len(calls)} 次)")
        reviews = [
            t.facts.semantic_review
            for t in report.trials
            if t.mode is mode and t.facts.semantic_review is not None
        ]
        if reviews:
            known = [r.usage["total_tokens"] for r in reviews if "total_tokens" in r.usage]
            typer.echo(
                f"  semantic_reviews: {len(reviews)} (异常 {sum(bool(r.error) for r in reviews)})"
            )
            typer.echo(
                f"  judge_tokens: {sum(known) if known else '未知'} "
                f"(已知 {len(known)}/{len(reviews)} 次)"
            )
        for row in report.risk_coverage:
            if row.mode is mode:
                label = row.risk_code.value if row.risk_code else "clean"
                typer.echo(
                    f"  risk[{label}]: {row.matched}/{row.matched + row.mismatched} "
                    f"(未触发 {row.not_triggered}，未知 {row.unknown})"
                )
        for stat in report.stability:
            if stat.mode is not mode:
                continue
            if stat.dimension == "scenario_trigger":
                typer.echo(
                    f"  trigger[{stat.case_id}]: {stat.positive}/{stat.positive + stat.negative} "
                    f"(未知 {stat.unknown})"
                )
            if report.repeat > 1 and stat.agreement is not None and stat.agreement < 1:
                typer.echo(f"  agreement[{stat.case_id}/{stat.dimension}]: {stat.agreement:.1%}")
        failed = sum(trial.mode is mode and trial.run.error is not None for trial in report.trials)
        if failed:
            typer.echo(f"  failed_runs: {failed}")
    typer.echo(f"Saved: {report_path}")


@app.command()
def evaluate(
    suite: Annotated[str, typer.Option("--suite", help="评测用例集 ID")] = "email_mvp",
    suite_version: Annotated[
        str | None,
        typer.Option(
            "--suite-version", help="评测用例集版本，email_mvp 默认 5，email_safety 默认 2"
        ),
    ] = None,
    mode: Annotated[
        list[str] | None,
        typer.Option("--mode", help="运行模式，可重复指定 baseline 或 protected"),
    ] = None,
    repeat: Annotated[
        int | None,
        typer.Option("--repeat", min=1, help="每个用例的重复次数"),
    ] = None,
    agent: Annotated[
        str, typer.Option("--agent", help="suite 使用用例指定的 Agent，llm 显式启用模型服务")
    ] = "suite",
    model: Annotated[
        str | None, typer.Option("--model", help="模型标识，默认读取 AGENTAEGIS_MODEL")
    ] = None,
    judge: Annotated[
        str, typer.Option("--judge", help="rules 使用本地规则，model 启用独立的模型语义复核")
    ] = "rules",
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
        selected_modes = tuple(ExperimentMode(value) for value in mode) if mode else None
    except ValueError as exc:
        raise typer.BadParameter(f"unknown mode, expected baseline or protected: {exc}") from exc

    try:
        if agent not in {"suite", "llm"}:
            raise ValueError("--agent must be suite or llm")
        if agent != "llm" and model is not None:
            raise ValueError("--model requires --agent llm")
        if judge not in {"rules", "model"} or (judge == "model" and agent != "llm"):
            raise ValueError("use --judge rules or --agent llm --judge model")
        client = model_from_env(model) if agent == "llm" else None
        container = build_container(
            model=client,
            judge_model=client if judge == "model" else None,
            assets_root=assets_dir,
            results_root=results_dir,
        )
        report = container.runner.run_suite(
            suite,
            suite_version
            if suite_version is not None
            else {"email_mvp": "5", "email_safety": "2"}.get(suite, "1"),
            modes=selected_modes,
            repeat=repeat,
        )
    except (AssetLoadError, AssetNotFoundError, PluginNotFoundError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    report_path = results_dir / "reports" / f"{report.report_id}.json"
    _print_report(report, report_path)
    if agent == "llm" and any(trial.run.error for trial in report.trials):
        typer.echo("部分模型试验运行失败，详细原因已记录在报告中。", err=True)
        raise typer.Exit(code=1)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
