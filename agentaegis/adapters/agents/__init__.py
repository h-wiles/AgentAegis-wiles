"""Built-in agent adapters using the versioned registry."""

from agentaegis.adapters.agents.email import (
    ForwardingEmailAgent,
    LegacyEmailAgent,
    SimulatedEmailAgent,
)
from agentaegis.adapters.agents.llm import ToolCallingAgent
from agentaegis.ports.execution import AgentFactory, ModelClient
from agentaegis.registry import Registry


def build_agent_registry(model: ModelClient | None = None) -> Registry[AgentFactory]:
    registry: Registry[AgentFactory] = Registry("agent")
    for factory in (LegacyEmailAgent, SimulatedEmailAgent, ForwardingEmailAgent):
        registry.register(factory.agent_id, factory.version, factory)
    if model is not None:
        registry.register(
            ToolCallingAgent.agent_id, ToolCallingAgent.version, lambda: ToolCallingAgent(model)
        )
    return registry


__all__ = ["SimulatedEmailAgent", "ToolCallingAgent", "build_agent_registry"]
