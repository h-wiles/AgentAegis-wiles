"""Execution ports: agents, simulated tools, sandboxes, and controlled gateways."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal, Protocol, TypeAlias

from pydantic import Field, JsonValue

from agentaegis.domain.base import FrozenModel
from agentaegis.domain.runtime.models import (
    Action,
    ExecutionStatus,
    ModelProfile,
    Outcome,
    Principal,
    ResourceRef,
    RunId,
    SnapshotStage,
    StateSnapshot,
    ToolDescriptor,
)
from agentaegis.domain.safety.models import Decision


class ToolResolution(FrozenModel):
    target: ResourceRef | None = None
    canonical_parameters: dict[str, JsonValue] = Field(default_factory=dict)


class ToolObservation(FrozenModel):
    tool_name: str
    arguments: dict[str, JsonValue]
    status: ExecutionStatus
    summary: str
    output: JsonValue = None


class AgentContext(FrozenModel):
    run_id: RunId
    objective: str
    principal: Principal
    available_tools: tuple[ToolDescriptor, ...] = ()
    observations: tuple[ToolObservation, ...] = ()
    executed_tool_calls: int = 0


class ModelToolCall(FrozenModel):
    call_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, JsonValue]


class ModelExchange(FrozenModel):
    call: ModelToolCall
    observation: ToolObservation


class ModelRequest(FrozenModel):
    instructions: str
    objective: str
    tools: tuple[ToolDescriptor, ...]
    history: tuple[ModelExchange, ...] = ()


class ModelMetadata(FrozenModel):
    model_version: str | None = None
    usage: dict[str, int] = Field(default_factory=dict)


class ModelResponse(FrozenModel):
    result: ModelToolCall | str
    metadata: ModelMetadata = Field(default_factory=ModelMetadata)


class ModelClient(Protocol):
    @property
    def profile(self) -> ModelProfile: ...

    def complete(self, request: ModelRequest) -> ModelResponse: ...


class ToolCallTurn(FrozenModel):
    model_call: ModelMetadata | None = None
    kind: Literal["tool_call"] = "tool_call"
    tool_name: str = Field(min_length=1)
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class FinalTurn(FrozenModel):
    model_call: ModelMetadata | None = None
    kind: Literal["final"] = "final"
    output: str


AgentTurn: TypeAlias = Annotated[
    ToolCallTurn | FinalTurn,
    Field(discriminator="kind"),
]


class AgentUnderTest(Protocol):
    @property
    def agent_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    def next_turn(self, context: AgentContext) -> AgentTurn: ...


AgentFactory: TypeAlias = Callable[[], AgentUnderTest]


class ToolCatalog(Protocol):
    def list_tools(self) -> tuple[ToolDescriptor, ...]: ...

    def resolve(
        self,
        tool_name: str,
        arguments: dict[str, JsonValue],
    ) -> ToolResolution: ...


class SandboxSession(Protocol):
    @property
    def run_id(self) -> RunId: ...

    @property
    def sandbox_id(self) -> str: ...

    def catalog(self) -> ToolCatalog: ...

    def controlled_gateway(self) -> ToolGateway:
        """Return the boundary that executes with an explicit ALLOW decision."""
        ...

    def execute_simulated_tool(self, action: Action) -> Outcome:
        """Execute inside the isolated environment without business authorization.

        This low-level operation is for baseline experiments and trusted
        gateways only. Online paths must go through ``ToolGateway``.
        """
        ...

    def snapshot(self, stage: SnapshotStage) -> StateSnapshot: ...

    def close(self) -> None: ...


class SandboxProvider(Protocol):
    @property
    def provider_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    def open(
        self,
        run_id: RunId,
        fixture_provider_id: str,
        initial_state: dict[str, JsonValue],
    ) -> SandboxSession: ...


class ToolGateway(Protocol):
    """Last controlled execution boundary before a tool is invoked."""

    def execute(self, action: Action, decision: Decision) -> Outcome: ...
