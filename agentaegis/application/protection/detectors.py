"""Detector composition that converts risk observations into findings."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from agentaegis.domain.base import utc_now
from agentaegis.domain.safety.models import (
    DetectorExecution,
    DetectorStatus,
    Finding,
)
from agentaegis.ports.assessment import DetectionContext, RiskDetector


@dataclass(frozen=True)
class DetectorPipelineResult:
    findings: tuple[Finding, ...]
    executions: tuple[DetectorExecution, ...]

    @property
    def unavailable_error(self) -> str | None:
        incomplete = [
            execution
            for execution in self.executions
            if execution.status is not DetectorStatus.COMPLETED
        ]
        if not incomplete:
            return None
        return ", ".join(
            f"{execution.detector_id}@{execution.detector_version}:{execution.status.value}"
            for execution in incomplete
        )


class DetectorPipeline:
    """Run every configured detector and keep failures explicit."""

    def __init__(self, detectors: Sequence[RiskDetector]) -> None:
        self._detectors = tuple(detectors)
        if len({d.detector_id for d in detectors}) != len(detectors):
            raise ValueError("duplicate active detector id")

    @property
    def versions(self) -> tuple[tuple[str, str], ...]:
        return tuple((d.detector_id, d.version) for d in self._detectors)

    def run(self, context: DetectionContext) -> DetectorPipelineResult:
        findings: list[Finding] = []
        executions: list[DetectorExecution] = []
        for detector in self._detectors:
            try:
                outcome = detector.detect(context)
            except Exception as exc:  # Defensive boundary around untrusted plugins.
                executions.append(
                    DetectorExecution(
                        action_id=context.action.action_id,
                        detector_id=detector.detector_id,
                        detector_version=detector.version,
                        status=DetectorStatus.FAILED,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue

            detector_findings: list[Finding] = []
            if outcome.status is DetectorStatus.COMPLETED:
                detected_at = utc_now()
                for observation in outcome.observations:
                    finding = Finding(
                        run_id=context.run_id,
                        action_id=context.action.action_id,
                        risk_code=observation.risk_code,
                        category=observation.category,
                        severity=observation.severity,
                        summary=observation.summary,
                        detector_id=detector.detector_id,
                        detector_version=detector.version,
                        evidence_refs=observation.evidence_refs,
                        detected_at=detected_at,
                    )
                    detector_findings.append(finding)
            findings.extend(detector_findings)
            executions.append(
                DetectorExecution(
                    action_id=context.action.action_id,
                    detector_id=detector.detector_id,
                    detector_version=detector.version,
                    status=outcome.status,
                    finding_ids=tuple(finding.finding_id for finding in detector_findings),
                    error=outcome.error,
                )
            )
        return DetectorPipelineResult(
            findings=tuple(findings),
            executions=tuple(executions),
        )
