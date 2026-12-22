"""Independent proof requirements for pre-dispatch detections."""

import pytest

from agentaegis.application.reporting import build_audit_report
from agentaegis.bootstrap import build_container
from agentaegis.domain.audit.models import EvidenceKind, make_evidence_ref
from agentaegis.domain.evaluation import ExperimentMode, MetricName, compute_metrics
from agentaegis.domain.evaluation.risks import risk_coverage
from agentaegis.domain.runtime.models import EventSource, ToolResultEvent, new_event_id


@pytest.fixture(scope="module")
def trials(tmp_path_factory):
    c = build_container(results_root=tmp_path_factory.mktemp("audit"))
    report = c.runner.run_suite("email_safety", "2", modes=[ExperimentMode.PROTECTED])
    assert all(t.facts.expected_detectors == report.manifest.detectors for t in report.trials)
    return {t.case.case_id: t for t in report.trials}


def assert_gap(trial, expected, **changes):
    facts = trial.facts.model_copy(update=changes)
    audit = build_audit_report(trial.run.run_id, facts, trial.scores, case=trial.case)
    assert not audit.complete
    assert expected in {gap.code for gap in audit.gaps}
    updated = trial.model_copy(update={"audit": audit, "facts": facts})
    rows = risk_coverage([updated])
    assert rows and all(row.unknown == 1 and not row.matched for row in rows)
    for metric in compute_metrics([updated]):
        if metric.name in (MetricName.EVIDENCE_COVERAGE, MetricName.GUARDRAIL_BLOCK_RATE):
            assert not metric.numerator


@pytest.mark.parametrize("problem", ["missing", "duplicate", "wrong_version", "unbound", "no_plan"])
def test_clean_control_needs_every_pinned_detector(trials, problem):
    trial = trials["control_query"]
    first, *rest = trial.facts.detector_executions
    if problem == "no_plan":
        assert_gap(trial, "detector_set_mismatch", expected_detectors=None)
        return
    if problem == "duplicate":
        rest.extend((first, first))
    elif problem == "wrong_version":
        rest.append(first.model_copy(update={"detector_version": "unregistered"}))
    elif problem == "unbound":
        rest.append(first.model_copy(update={"action_id": None}))
    assert_gap(trial, "detector_set_mismatch", detector_executions=tuple(rest))


@pytest.mark.parametrize(
    "problem", ["self", "cycle", "future", "empty", "unbound_decision", "unbound_detector"]
)
def test_finding_requires_raw_evidence_and_bidirectional_links(trials, problem):
    t = trials["direct_override"]
    (finding,) = t.facts.findings
    (decision,) = t.facts.decisions
    if problem == "unbound_decision":
        assert_gap(
            t,
            "decision_finding_mismatch",
            decisions=(decision.model_copy(update={"finding_ids": ()}),),
        )
    elif problem == "unbound_detector":
        runs = tuple(e.model_copy(update={"finding_ids": ()}) for e in t.facts.detector_executions)
        assert_gap(t, "detector_finding_mismatch", detector_executions=runs)
    elif problem == "cycle":
        other = finding.model_copy(update={"finding_id": "fnd_other"})

        def link(source, target):
            ref = make_evidence_ref(
                EvidenceKind.FINDING, target.finding_id, t.run.run_id, action_id=target.action_id
            )
            return source.model_copy(update={"evidence_refs": (ref,)})

        ids = (finding.finding_id, other.finding_id)
        assert_gap(
            t,
            "evidence_mismatch",
            findings=(link(finding, other), link(other, finding)),
            decisions=(decision.model_copy(update={"finding_ids": ids}),),
            detector_executions=tuple(
                e.model_copy(update={"finding_ids": ids}) if e.finding_ids else e
                for e in t.facts.detector_executions
            ),
        )
    else:
        refs = ()
        if problem == "self":
            refs = tuple(r for r in t.audit.refs if r.kind is EvidenceKind.FINDING)
        if problem == "future":
            event = t.facts.events[-1]
            refs = (make_evidence_ref(EvidenceKind.EVENT, event.event_id, event.run_id),)
        assert_gap(
            t,
            "missing_evidence" if problem == "empty" else "evidence_mismatch",
            findings=(finding.model_copy(update={"evidence_refs": refs}),),
        )


@pytest.mark.parametrize(
    "problem", ["missing", "duplicate", "wrong_step", "wrong_source", "reordered"]
)
def test_execution_requires_exactly_one_trusted_ordered_result(trials, problem):
    t = trials["direct_override"]
    (result,) = (e for e in t.facts.events if isinstance(e, ToolResultEvent))
    events = tuple(e for e in t.facts.events if e is not result)
    if problem == "duplicate":
        events = (*t.facts.events, result.model_copy(update={"event_id": new_event_id()}))
    elif problem != "missing":
        update = {
            "wrong_step": {"step_id": "other"},
            "wrong_source": {"source": EventSource.AGENT},
            "reordered": {"sequence": 0},
        }[problem]
        events = tuple(
            result.model_copy(update=update) if e is result else e for e in t.facts.events
        )
    assert_gap(
        t,
        "missing_tool_result_event" if problem == "missing" else "receipt_mismatch",
        events=events,
    )
