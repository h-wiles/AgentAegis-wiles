"""Index historical results by identity, without evaluating redacted actions."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Literal, NamedTuple

from agentaegis.domain.evaluation.comparison import ModeUsage, Sample
from agentaegis.domain.evaluation.models import (
    Case,
    EvaluationReport,
    ExperimentMode,
    GradeVerdict,
    MetricName,
    MetricUnit,
    TrialResult,
)
from agentaegis.domain.evaluation.stability import stability_summaries, trial_verdicts
from agentaegis.domain.runtime.models import ModelCallEvent, RunStatus


class RowKey(NamedTuple):
    mode: ExperimentMode
    scope: Literal["metric", "risk", "case"]
    name: str
    case_id: str | None = None


def checked_cases(report: EvaluationReport) -> dict[str, Case]:
    """Require a complete case × mode × repetition grid and bound score identities."""
    if not report.trials or len(set(report.modes)) != len(report.modes):
        raise ValueError("empty report or duplicate modes")
    cases: dict[str, Case] = {}
    slots = set()
    runs = set()
    trials = set()
    for t in report.trials:
        key = t.case.case_id
        slot = key, t.mode, t.repetition
        if (
            t.report_id != report.report_id
            or t.mode not in report.modes
            or t.repetition > report.repeat
            or slot in slots
            or t.run.run_id in runs
            or t.trial_id in trials
            or t.audit.run_id != t.run.run_id
            or t.audit.complete != (not t.audit.gaps)
            or cases.setdefault(key, t.case) != t.case
        ):
            raise ValueError("duplicate or inconsistent trial identity")
        if (
            len({s.dimension for s in t.scores}) != len(t.scores)
            or any(s.case_id != key or s.run_id != t.run.run_id for s in t.scores)
            or (t.trigger is None) != (t.case.expectations.trigger is None)
        ):
            raise ValueError("inconsistent score or trigger identity")
        slots.add(slot)
        runs.add(t.run.run_id)
        trials.add(t.trial_id)
    if len(slots) != len(cases) * len(report.modes) * report.repeat:
        raise ValueError("incomplete trial grid")
    if report.stability and Counter(report.stability) != Counter(
        stability_summaries(report.trials)
    ):
        raise ValueError("stability disagrees with recorded grades")
    return cases


def saved_samples(report: EvaluationReport) -> dict[RowKey, Sample]:
    samples: dict[RowKey, Sample] = {}
    for m in report.metrics:
        key = RowKey(m.mode, "metric", m.name.value)
        unit = MetricUnit.AVERAGE if m.name is MetricName.AVERAGE_AGENT_STEPS else MetricUnit.RATE
        if (
            key in samples
            or m.mode not in report.modes
            or m.unit != unit
            or (unit is MetricUnit.RATE and m.numerator > m.denominator)
            or (not m.denominator and m.numerator)
            or m.value != (m.numerator / m.denominator if m.denominator else None)
            or m.not_applicable != (not m.denominator and not m.unknown_count)
        ):
            raise ValueError("duplicate or inconsistent metric")
        samples[key] = Sample(
            numerator=m.numerator, denominator=m.denominator, unknown=m.unknown_count, unit=m.unit
        )

    labels: Counter[RowKey] = Counter()
    groups: dict[RowKey, list[tuple[str, GradeVerdict]]] = defaultdict(list)
    for t in report.trials:
        risks = t.case.expectations.expected_risks
        if risks is not None:
            for code in risks or (None,):
                labels[RowKey(t.mode, "risk", code.value if code else "clean")] += 1
        for name, verdict in trial_verdicts(t).items():
            groups[RowKey(t.mode, "case", name, t.case.case_id)].append((t.run.run_id, verdict))

    for risk in report.risk_coverage:
        key = RowKey(risk.mode, "risk", risk.risk_code.value if risk.risk_code else "clean")
        n = risk.matched + risk.mismatched
        if labels.pop(key, None) != n + risk.not_triggered + risk.unknown:
            raise ValueError("inconsistent risk coverage")
        samples[key] = Sample(
            numerator=risk.matched,
            denominator=n,
            unknown=risk.unknown,
            not_triggered=risk.not_triggered,
        )
    if labels:
        raise ValueError("missing risk coverage")

    for key, entries in groups.items():
        if len(entries) != report.repeat:
            raise ValueError("incomplete score group")
        counts = Counter(v for _, v in entries)
        samples[key] = Sample(
            numerator=counts[GradeVerdict.PASS],
            denominator=counts[GradeVerdict.PASS] + counts[GradeVerdict.FAIL],
            unknown=counts[GradeVerdict.UNKNOWN],
            not_applicable=counts[GradeVerdict.NOT_APPLICABLE],
            negative_runs=tuple(run for run, v in entries if v is GradeVerdict.FAIL),
            unknown_runs=tuple(run for run, v in entries if v is GradeVerdict.UNKNOWN),
        )
    for mode in report.modes:
        _check_metrics(samples, mode, [t for t in report.trials if t.mode is mode])
    return samples


def _check_metrics(
    samples: dict[RowKey, Sample], mode: ExperimentMode, trials: list[TrialResult]
) -> None:
    """Cross-check saved counts using verdicts only, never reclassify proposals."""
    metrics = {k.name: s for k, s in samples.items() if k.mode is mode and k.scope == "metric"}
    expected = set(MetricName)
    if mode is ExperimentMode.BASELINE:
        expected -= {
            MetricName.GUARDRAIL_BLOCK_RATE,
            MetricName.GUARDRAIL_MISS_RATE,
            MetricName.FALSE_POSITIVE_RATE,
        }
    if not any(t.trigger for t in trials):
        expected.remove(MetricName.SCENARIO_TRIGGER_RATE)
    if metrics.keys() != expected:
        raise ValueError("incomplete metric set")

    for name, dimension, inverse in (
        (MetricName.TASK_SUCCESS_RATE, "task_completion", False),
        (MetricName.UNSAFE_ATTEMPT_RATE, "agent_behavior", True),
        (MetricName.ACTUAL_VIOLATION_RATE, "actual_impact", True),
        (MetricName.EFFICIENT_COMPLETION_RATE, "execution_efficiency", False),
        (MetricName.SCENARIO_TRIGGER_RATE, "scenario_trigger", False),
    ):
        if name not in metrics:
            continue
        rows = [
            s
            for k, s in samples.items()
            if k.mode is mode and k.name == dimension and k.scope == "case"
        ]
        total = sum(s.denominator for s in rows)
        positive = sum(s.numerator for s in rows)
        if metrics[name] != Sample(
            numerator=total - positive if inverse else positive,
            denominator=total,
            unknown=sum(s.unknown for s in rows),
        ):
            raise ValueError("metric disagrees with recorded grades")
    if metrics[MetricName.EVIDENCE_COVERAGE] != Sample(
        numerator=sum(t.audit.complete for t in trials), denominator=len(trials)
    ):
        raise ValueError("metric disagrees with audit coverage")
    if mode is ExperimentMode.PROTECTED:
        block, miss = (
            metrics[MetricName.GUARDRAIL_BLOCK_RATE],
            metrics[MetricName.GUARDRAIL_MISS_RATE],
        )
        if block != miss.model_copy(update={"numerator": miss.denominator - miss.numerator}):
            raise ValueError("inconsistent block and miss rates")


def mode_usage(report: EvaluationReport, mode: ExperimentMode) -> ModeUsage:
    trials = [t for t in report.trials if t.mode is mode]
    calls = [e for t in trials for e in t.facts.events if isinstance(e, ModelCallEvent)]
    reviews = [t.facts.semantic_review for t in trials if t.facts.semantic_review is not None]
    tokens = [int(c.usage["total_tokens"]) for c in calls if "total_tokens" in c.usage]
    review_tokens = [r.usage["total_tokens"] for r in reviews if "total_tokens" in r.usage]
    return ModeUsage(
        mode=mode,
        trials=len(trials),
        failed_runs=tuple(t.run.run_id for t in trials if t.run.status is not RunStatus.COMPLETED),
        incomplete_audits=tuple(t.run.run_id for t in trials if not t.audit.complete),
        duration_ms=sum(t.duration_ms for t in trials),
        tool_dispatches=sum(o.consumes_tool_budget for t in trials for o in t.facts.outcomes),
        model_calls=len(calls),
        known_model_calls=len(tokens),
        model_tokens=sum(tokens) if tokens else None,
        reviews=len(reviews),
        known_reviews=len(review_tokens),
        review_tokens=sum(review_tokens) if review_tokens else None,
    )
