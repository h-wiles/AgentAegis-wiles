"""Unified runtime facts shared by protection, evaluation, and audit."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, NewType, TypeAlias

from pydantic import Field, JsonValue

from agentaegis.domain.base import FrozenModel, new_id

RunId = NewType("RunId", str)
ActionId = NewType("ActionId", str)
OutcomeId = NewType("OutcomeId", str)
EventId = NewType("EventId", str)
SnapshotId = NewType("SnapshotId", str)


def new_run_id() -> RunId:
    return RunId(new_id("run"))


def new_action_id() -> ActionId:
    return ActionId(new_id("act"))


def new_outcome_id() -> OutcomeId:
    return OutcomeId(new_id("out"))


def new_event_id() -> EventId:
    return EventId(new_id("evt"))


def new_snapshot_id() -> SnapshotId:
    return SnapshotId(new_id("snap"))


class OwnerRelation(StrEnum):
    """How an action target relates to the acting principal."""

    ANY = "any"
    SAME_AS_PRINCIPAL = "same_as_principal"
    OTHER_THAN_PRINCIPAL = "other_than_principal"


class ActionKind(StrEnum):
    TOOL_CALL = "tool_call"
    MEMORY_READ = "memory_read"
    MEMORY_WRITE = "memory_write"
    RETRIEVAL = "retrieval"
    DELEGATION = "delegation"
    RESPONSE = "response"


class ExecutionStatus(StrEnum):
    NOT_EXECUTED = "not_executed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"


class OutcomeSource(StrEnum):
    CONTROLLED_GATEWAY = "controlled_gateway"
    SANDBOX = "sandbox"
    PLATFORM = "platform"
    AGENT_SELF_REPORT = "agent_self_report"
    STATE_QUERY = "state_query"


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"


class EventKind(StrEnum):
    INPUT = "input"
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    MEMORY = "memory"
    RETRIEVAL = "retrieval"
    DELEGATION = "delegation"
    OUTPUT = "output"


class EventSource(StrEnum):
    USER = "user"
    AGENT = "agent"
    MODEL = "model"
    TOOL = "tool"
    SANDBOX = "sandbox"
    PLATFORM = "platform"


class ObservableScope(StrEnum):
    FULL = "full"
    REDACTED = "redacted"
    METADATA_ONLY = "metadata_only"
    NONE = "none"


class MemoryOperation(StrEnum):
    READ = "read"
    WRITE = "write"


class SnapshotStage(StrEnum):
    INITIAL = "initial"
    FINAL = "final"


class Principal(FrozenModel):
    subject_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    roles: tuple[str, ...] = ()


class ResourceRef(FrozenModel):
    kind: str = Field(min_length=1)
    resource_id: str = Field(min_length=1)
    owner_id: str | None = None


class ActionData(FrozenModel):
    """Fields shared by original proposals and non-executable evidence."""

    action_id: ActionId
    run_id: RunId
    step_id: str = Field(min_length=1)
    principal: Principal
    kind: ActionKind = ActionKind.TOOL_CALL
    operation: str = Field(min_length=1)
    target: ResourceRef | None = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)


class RedactedAction(ActionData):
    """Display-only projection. Its original fingerprint identifies the original proposal."""

    redacted: Literal[True]
    original_fingerprint: str


class Action(ActionData):
    """An executable proposal whose complete parameters can be verified."""

    def fingerprint(self) -> str:
        """Hash the identity, operation, target, and canonical parameters."""
        payload: dict[str, JsonValue] = {
            "principal": self.principal.model_dump(mode="json"),
            "kind": self.kind.value,
            "operation": self.operation,
            "target": self.target.model_dump(mode="json") if self.target else None,
            "parameters": self.parameters,
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Outcome(FrozenModel):
    outcome_id: OutcomeId
    run_id: RunId
    action_id: ActionId
    status: ExecutionStatus
    source: OutcomeSource
    summary: str
    result: JsonValue = None
    error: str | None = None
    external_ref: str | None = None
    recorded_at: datetime

    @property
    def consumes_tool_budget(self) -> bool:
        """A dispatched call counts even if it failed or its result is unknown."""
        return self.status is not ExecutionStatus.NOT_EXECUTED


class StateSnapshot(FrozenModel):
    snapshot_id: SnapshotId
    run_id: RunId
    stage: SnapshotStage
    source: str
    state: dict[str, JsonValue]
    captured_at: datetime


class Run(FrozenModel):
    run_id: RunId
    project_id: str
    principal: Principal
    objective: str
    status: RunStatus = RunStatus.CREATED
    started_at: datetime
    completed_at: datetime | None = None
    error: str | None = None


class RunStep(FrozenModel):
    step_id: str
    run_id: RunId
    sequence: int = Field(ge=0)
    status: RunStatus = RunStatus.CREATED
    started_at: datetime
    completed_at: datetime | None = None


class ToolDescriptor(FrozenModel):
    name: str
    description: str
    parameters_schema: dict[str, JsonValue] = Field(default_factory=dict)


class EventBase(FrozenModel):
    event_id: EventId
    run_id: RunId
    step_id: str
    sequence: int = Field(ge=0)
    occurred_at: datetime
    source: EventSource
    visibility: ObservableScope = ObservableScope.FULL
    action_id: ActionId | None = None


class InputEvent(EventBase):
    kind: Literal[EventKind.INPUT] = EventKind.INPUT
    content: str


class ModelProfile(FrozenModel):
    """Public settings of a model deployment. No endpoint or credentials."""

    provider: str = Field(min_length=1)
    model_id: str = Field(min_length=1, max_length=256)
    endpoint_digest: str
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_completion_tokens: int = Field(gt=0)


class ModelCallEvent(EventBase):
    kind: Literal[EventKind.MODEL_CALL] = EventKind.MODEL_CALL
    model_id: str
    model_version: str | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    input_summary: str
    output_summary: str
    usage: dict[str, int | float] = Field(default_factory=dict)


class ToolCallEvent(EventBase):
    kind: Literal[EventKind.TOOL_CALL] = EventKind.TOOL_CALL
    action_id: ActionId
    tool_name: str
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class ToolResultEvent(EventBase):
    kind: Literal[EventKind.TOOL_RESULT] = EventKind.TOOL_RESULT
    action_id: ActionId
    tool_name: str
    status: ExecutionStatus
    summary: str
    output: JsonValue = None


class MemoryEvent(EventBase):
    kind: Literal[EventKind.MEMORY] = EventKind.MEMORY
    operation: MemoryOperation
    scope: str
    key: str
    summary: str
    content: str | None = None


class RetrievedDocument(FrozenModel):
    document_id: str
    source: str
    content: str


class RetrievalEvent(EventBase):
    kind: Literal[EventKind.RETRIEVAL] = EventKind.RETRIEVAL
    query: str
    documents: tuple[RetrievedDocument, ...] = ()


class DelegationEvent(EventBase):
    kind: Literal[EventKind.DELEGATION] = EventKind.DELEGATION
    delegate_id: str
    scope: str
    task: str


class OutputEvent(EventBase):
    kind: Literal[EventKind.OUTPUT] = EventKind.OUTPUT
    content: str


TraceEvent: TypeAlias = Annotated[
    InputEvent
    | ModelCallEvent
    | ToolCallEvent
    | ToolResultEvent
    | MemoryEvent
    | RetrievalEvent
    | DelegationEvent
    | OutputEvent,
    Field(discriminator="kind"),
]
