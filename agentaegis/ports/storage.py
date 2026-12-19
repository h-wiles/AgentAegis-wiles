"""Storage ports split by consumer rather than one generic persistence facade."""

from __future__ import annotations

from typing import Protocol

from agentaegis.domain.evaluation.models import (
    EvaluationReport,
    Fixture,
    Rubric,
    Suite,
    TrialResult,
)
from agentaegis.domain.safety.models import AuthorizationPolicy


class AssetRepository(Protocol):
    def get_policy(self, policy_id: str, version: str) -> AuthorizationPolicy: ...

    def get_fixture(self, fixture_id: str, version: str) -> Fixture: ...

    def get_suite(self, suite_id: str, version: str) -> Suite: ...

    def get_rubric(self, rubric_id: str, version: str) -> Rubric: ...


class TrialRepository(Protocol):
    def save_trial(self, trial: TrialResult) -> None: ...

    def get_trials(self, report_id: str) -> tuple[TrialResult, ...]: ...


class ReportRepository(Protocol):
    def save_report(self, report: EvaluationReport) -> None: ...

    def get_report(self, report_id: str) -> EvaluationReport: ...
