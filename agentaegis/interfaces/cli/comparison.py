"""Text and JSON views of version comparisons."""

from pathlib import Path
from typing import Annotated

import typer

from agentaegis.application.reporting import compare_saved_reports
from agentaegis.bootstrap import build_report_repository
from agentaegis.domain.evaluation.comparison import (
    Change,
    ComparisonRow,
    ModeUsage,
    ReportComparison,
    Sample,
)
from agentaegis.domain.evaluation.models import ExperimentMode, MetricUnit
from agentaegis.ports.errors import AssetNotFoundError, StorageError


def _counts(sample: Sample | None) -> str:
    if sample is None:
        return "缺失"
    if not (sample.denominator or sample.unknown or sample.not_triggered):
        return "不适用"
    text = f"{sample.numerator}/{sample.denominator}"
    if sample.unit is MetricUnit.AVERAGE and sample.denominator:
        text += f" ({sample.numerator / sample.denominator:.2f})"
    if sample.unknown:
        text += f" 未知={sample.unknown}"
    if sample.not_triggered:
        text += f" 未触发={sample.not_triggered}"
    if sample.not_applicable:
        text += f" 不适用={sample.not_applicable}"
    return text


def _format_row(row: ComparisonRow) -> str:
    name = f"{row.case_id}/{row.name}" if row.case_id else f"{row.scope}/{row.name}"
    delta = ""
    if row.delta and row.candidate:
        if row.candidate.unit is MetricUnit.RATE:
            delta = f" ({row.delta * 100:+.2f} 个百分点)"
        else:
            delta = f" ({row.delta:+.2f})"
    line = f"  {name}  {_counts(row.baseline)} → {_counts(row.candidate)}{delta}  {row.change}"
    if row.candidate and row.change in (Change.REGRESSED, Change.INSUFFICIENT):
        runs = row.candidate.negative_runs + row.candidate.unknown_runs
        if runs:
            line += "  " + ", ".join(runs)
    return line


def _usage(item: ModeUsage) -> str:
    text = (
        f"{item.trials} 次试验，失败 {len(item.failed_runs)}，"
        f"审计缺口 {len(item.incomplete_audits)}，"
        f"总耗时 {item.duration_ms:.0f} ms，工具下发 {item.tool_dispatches} 次"
    )
    if item.model_calls:
        tokens = item.model_tokens if item.model_tokens is not None else "未知"
        text += f"，模型 tokens {tokens}（已知 {item.known_model_calls}/{item.model_calls} 次）"
    if item.reviews:
        tokens = item.review_tokens if item.review_tokens is not None else "未知"
        text += f"，复核 tokens {tokens}（已知 {item.known_reviews}/{item.reviews} 次）"
    return text


def _print_comparison(result: ReportComparison) -> None:
    sides = (("参考", result.baseline), ("候选", result.candidate))
    for label, side in sides:
        typer.echo(
            f"{label} {side.report_id}  {result.suite_id}@{side.suite_version}  "
            f"平台 {side.platform_version or '未知'}  {side.repeat} 轮"
        )
        if side.source_report_id:
            typer.echo(f"  复评来源 {side.source_report_id}")
    if result.differences:
        typer.echo("条件变化  " + ", ".join(result.differences))
    if result.incompatible:
        typer.echo("仅并列展示，比较条件不一致  " + ", ".join(result.incompatible))
    if result.warnings:
        typer.echo("旧报告缺少基准摘要，无法核实完整的基准内容")
    for mode in dict.fromkeys(r.mode for r in result.rows):
        typer.echo(f"[{mode.value}]")
        for label, side in sides:
            item = next((u for u in side.usage if u.mode is mode), None)
            typer.echo(f"  {label}  " + (_usage(item) if item else "缺失"))
        for scope in ("metric", "risk", "case"):
            for row in result.rows:
                if row.mode is not mode or row.scope != scope:
                    continue
                if scope == "case" and row.change in (
                    Change.UNCHANGED,
                    Change.NOT_APPLICABLE,
                    Change.INCOMPATIBLE,
                ):
                    continue
                typer.echo(_format_row(row))
    regressions = sum(row.change is Change.REGRESSED for row in result.rows)
    typer.echo(f"结论  {result.verdict}  退化项 {regressions}")


def compare(
    baseline: Annotated[str, typer.Option("--baseline", help="参考报告 ID")],
    candidate: Annotated[str, typer.Option("--candidate", help="候选报告 ID")],
    mode: Annotated[
        ExperimentMode | None, typer.Option(help="只对比两份报告共有的指定模式")
    ] = None,
    results_dir: Annotated[Path, typer.Option(help="报告所在的结果根目录")] = Path("results"),
    as_json: Annotated[bool, typer.Option("--json", help="向标准输出写入完整 JSON")] = False,
    fail_on_regression: Annotated[
        bool, typer.Option("--fail-on-regression", help="检测到退化返回 1，无法确认返回 3")
    ] = False,
) -> None:
    """只读对比两份已保存的评测报告，列出指标差异与逐例退化。"""
    try:
        result = compare_saved_reports(
            build_report_repository(results_dir), baseline, candidate, mode=mode
        )
    except (AssetNotFoundError, StorageError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        _print_comparison(result)
    if fail_on_regression and result.verdict != "no_regression":
        raise typer.Exit(code=1 if result.verdict == "regression" else 3)
