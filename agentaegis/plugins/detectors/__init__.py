"""Built-in detector registry."""

from agentaegis.plugins.detectors.builtin import (
    PromptInjectionDetector,
    SensitiveDataDetector,
    SequenceDetector,
)
from agentaegis.ports.assessment import RiskDetector
from agentaegis.registry import Registry


def build_detector_registry() -> Registry[RiskDetector]:
    registry: Registry[RiskDetector] = Registry("detector")
    for detector in (PromptInjectionDetector(), SensitiveDataDetector(), SequenceDetector()):
        registry.register(detector.detector_id, detector.version, detector)
    return registry


__all__ = [
    "PromptInjectionDetector",
    "SensitiveDataDetector",
    "SequenceDetector",
    "build_detector_registry",
]
