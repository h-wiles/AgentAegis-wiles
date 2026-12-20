"""In-memory trial repository for independent application execution."""

from __future__ import annotations

from agentaegis.domain.evaluation.models import TrialResult
from agentaegis.domain.evaluation.views import trial_view


class InMemoryTrialRepository:
    def __init__(self) -> None:
        self._trials: dict[str, TrialResult] = {}

    def save_trial(self, trial: TrialResult) -> None:
        self._trials[trial.trial_id] = trial_view(trial)

    def get_trials(self, report_id: str) -> tuple[TrialResult, ...]:
        return tuple(
            trial for trial in self._trials.values() if trial.report_id == report_id
        )
