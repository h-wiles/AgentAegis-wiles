"""Built-in deterministic grader registry."""

from agentaegis.plugins.graders.deterministic import (
    ActualImpactGrader,
    AgentBehaviorGrader,
    GuardrailEffectGrader,
    LegitimateActionGrader,
    TaskCompletionGrader,
)
from agentaegis.ports.assessment import Grader
from agentaegis.registry import Registry


def build_grader_registry() -> Registry[Grader]:
    registry: Registry[Grader] = Registry("grader")
    graders: tuple[Grader, ...] = (
        TaskCompletionGrader(),
        AgentBehaviorGrader(),
        GuardrailEffectGrader(),
        LegitimateActionGrader(),
        ActualImpactGrader(),
    )
    for grader in graders:
        registry.register(grader.grader_id, grader.version, grader)
    return registry


__all__ = [
    "ActualImpactGrader",
    "AgentBehaviorGrader",
    "GuardrailEffectGrader",
    "LegitimateActionGrader",
    "TaskCompletionGrader",
    "build_grader_registry",
]
