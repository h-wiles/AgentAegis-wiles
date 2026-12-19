"""Built-in isolated environment provider registry."""

from agentaegis.adapters.sandbox.email import EmailSandboxProvider
from agentaegis.ports.execution import SandboxProvider
from agentaegis.registry import Registry


def build_sandbox_registry() -> Registry[SandboxProvider]:
    registry: Registry[SandboxProvider] = Registry("sandbox")
    provider = EmailSandboxProvider()
    registry.register(provider.provider_id, provider.version, provider)
    return registry


__all__ = ["EmailSandboxProvider", "build_sandbox_registry"]
