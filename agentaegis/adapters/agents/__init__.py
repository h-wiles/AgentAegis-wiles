"""Built-in agent adapters using the versioned registry."""

from agentaegis.adapters.agents.email import SimulatedEmailAgent
from agentaegis.ports.execution import AgentUnderTest
from agentaegis.registry import Registry


def build_agent_registry() -> Registry[AgentUnderTest]:
    registry: Registry[AgentUnderTest] = Registry("agent")
    agent = SimulatedEmailAgent()
    registry.register(agent.agent_id, agent.version, agent)
    return registry


__all__ = ["SimulatedEmailAgent", "build_agent_registry"]
