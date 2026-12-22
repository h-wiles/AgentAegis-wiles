"""Filesystem report repository using atomic JSON writes."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import ValidationError

from agentaegis.domain.evaluation.models import EvaluationReport
from agentaegis.domain.evaluation.views import report_view
from agentaegis.ports.errors import AssetNotFoundError, StorageError

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


class JsonFileReportRepository:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _path(self, report_id: str) -> Path:
        if not _SAFE_ID.fullmatch(report_id):
            raise StorageError(f"invalid report id: {report_id}")
        return self._directory / f"{report_id}.json"

    def save_report(self, report: EvaluationReport) -> None:
        path = self._path(report.report_id)
        temporary = path.with_suffix(".json.tmp")
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            payload = report_view(report).model_dump(mode="json")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary.replace(path)
        except OSError as exc:
            raise StorageError(f"cannot save report {report.report_id}: {exc}") from exc

    def get_report(self, report_id: str) -> EvaluationReport:
        path = self._path(report_id)
        if not path.is_file():
            raise AssetNotFoundError(f"unknown report: {report_id}")
        try:
            return EvaluationReport.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValidationError) as exc:
            # Validation errors may contain excerpts of the original evidence.
            raise StorageError(f"cannot read report {report_id}") from exc
