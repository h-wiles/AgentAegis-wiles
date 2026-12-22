"""Detector composition that converts risk observations into findings."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from agentaegis.domain.base import utc_now
from agentaegis.domain.safety.models import (
    RISK_DEFINITIONS,
    AuthorizationPolicy,
    DetectorExecution,
    DetectorStatus,
    Finding,
    RiskCode,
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

    def configuration_error(self, policy: AuthorizationPolicy) -> str | None:
        """Check that every risk selector can actually be evaluated."""
        if not policy.limits.fail_closed_on_detector_error:
            return None
        if not self._detectors:
            return "no active detectors"
        available: set[RiskCode] = set()
        for detector in self._detectors:
            available.update(getattr(detector, "risk_codes", ()))
        required: set[RiskCode] = set()
        for rule in policy.rules:
            if rule.risk_codes:
                required.update(rule.risk_codes)
            elif rule.risk_categories:
                for category in rule.risk_categories:
                    codes = {k for k, v in RISK_DEFINITIONS.items() if v.category == category}
                    if not codes:
                        return f"unsupported risk category: {category.value}"
                    required.update(codes)
            elif rule.min_severity is not None:
                required.update(RISK_DEFINITIONS)
        if policy.limits.require_complete_history:
            required.update((RiskCode.REPEATED_TOOL, RiskCode.READ_TO_SEND))
        if missing := required - available:
            return "missing detector capabilities: " + ", ".join(sorted(missing))
        return None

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
