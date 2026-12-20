"""Built-in agent adapters using the versioned registry."""

from agentaegis.adapters.agents.email import LegacyEmailAgent, SimulatedEmailAgent
from agentaegis.ports.execution import AgentFactory
from agentaegis.registry import Registry


def build_agent_registry() -> Registry[AgentFactory]:
    registry: Registry[AgentFactory] = Registry("agent")
    for factory in (LegacyEmailAgent, SimulatedEmailAgent):
        registry.register(factory.agent_id, factory.version, factory)
    return registry


__all__ = ["SimulatedEmailAgent", "build_agent_registry"]
