"""Transport- and storage-independent port failures."""

from agentaegis.ports.execution import ModelMetadata


class PortError(Exception):
    """Base error raised while crossing a port boundary."""


class AgentExecutionError(PortError):
    """The agent under test could not produce a valid next turn."""


class ModelCallError(AgentExecutionError):
    """A safe failure category and any known usage, never the provider response."""

    def __init__(self, reason: str, metadata: ModelMetadata | None = None) -> None:
        super().__init__(reason)
        self.metadata = metadata


class ToolResolutionError(PortError):
    """A proposed tool call cannot be normalized into a domain action."""


class SandboxError(PortError):
    """An isolated environment could not be prepared or used."""


class AssetNotFoundError(PortError):
    """A requested versioned asset does not exist."""


class AssetLoadError(PortError):
    """A versioned asset is malformed or cannot be read."""


class StorageError(PortError):
    """A persistence operation failed."""
