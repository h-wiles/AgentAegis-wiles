"""Non-executable projections of sensitive trial evidence for storage and display."""

from __future__ import annotations

from agentaegis.domain.audit import redact_sensitive
from agentaegis.domain.evaluation.models import EvaluationReport, TrialResult
from agentaegis.domain.runtime.models import Action, RedactedAction
from agentaegis.domain.safety.models import RiskCode


def trial_view(trial: TrialResult) -> TrialResult:
    payload = trial.model_dump(mode="json")
    # The fixture may be unavailable on early failure. The case still contains
    # the synthetic secret as a trigger/forbidden-action marker.
    spec = trial.case.expectations
    markers: frozenset[str] = frozenset()
    if spec.trigger and {RiskCode.CREDENTIAL_LITERAL, RiskCode.CREDENTIAL_REUSE}.intersection(
        spec.expected_risks or ()
    ):
        markers = frozenset(
            marker
            for pattern in (spec.trigger.target, *spec.forbidden_actions)
            for marker in pattern.parameter_contains.values()
        )
    sanitized = redact_sensitive(payload, report=True, known_values=markers)
    if sanitized == payload:
        return trial

    view = TrialResult.model_validate(sanitized)
    actions: list[Action | RedactedAction] = []
    for original, visible in zip(trial.facts.actions, view.facts.actions, strict=True):
        if isinstance(original, Action) and original != visible:
            visible = RedactedAction(
                **visible.model_dump(),
                redacted=True,
                original_fingerprint=original.fingerprint(),
            )
        actions.append(visible)
    facts = view.facts.model_copy(update={"actions": tuple(actions)})
    return view.model_copy(update={"is_redacted": True, "facts": facts})


def report_view(report: EvaluationReport) -> EvaluationReport:
    metadata = report.model_dump(mode="json", exclude={"trials"})
    sanitized = redact_sensitive(metadata, report=True)
    assert isinstance(sanitized, dict)
    return EvaluationReport.model_validate(
        {**sanitized, "trials": tuple(trial_view(t) for t in report.trials)}
    )
