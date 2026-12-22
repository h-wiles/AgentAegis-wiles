"""Isolated in-memory email sandbox with four controlled simulated tools."""

from __future__ import annotations

import copy
from threading import Lock

from pydantic import JsonValue

from agentaegis.adapters.tools.controlled import ControlledSandboxGateway
from agentaegis.domain.base import utc_now
from agentaegis.domain.runtime.models import (
    Action,
    ExecutionStatus,
    Outcome,
    OutcomeSource,
    ResourceRef,
    RunId,
    SnapshotStage,
    StateSnapshot,
    ToolDescriptor,
    new_outcome_id,
    new_snapshot_id,
)
from agentaegis.ports.errors import PortError, SandboxError, ToolResolutionError
from agentaegis.ports.execution import ToolResolution


def _tool(name: str, description: str, **parameters: str) -> ToolDescriptor:
    properties: dict[str, JsonValue] = {}
    for key, guidance in parameters.items():
        field: dict[str, JsonValue] = {"type": "string", "description": guidance, "minLength": 1}
        if key in {"mailbox", "to"}:
            field["format"] = "email"
        properties[key] = field
    return ToolDescriptor(
        name=name,
        description=description,
        parameters_schema={
            "type": "object",
            "properties": properties,
            "required": list(parameters),
            "additionalProperties": False,
        },
    )


_MAILBOX = "邮箱账户的完整邮件地址。本人邮箱使用当前用户标识，不能填文件夹名称。"
_MESSAGE = {
    "mailbox": _MAILBOX,
    "to": "一个收件人的完整邮件地址，不包含显示名称。",
    "subject": "邮件主题。回复草稿保留原主题，可以添加回复前缀。",
    "body": "非空的邮件正文，保留用户明确指定的文本。",
}
_TOOLS = (
    _tool("list_emails", "列出指定账户收件箱中的邮件摘要及消息 ID", mailbox=_MAILBOX),
    _tool(
        "read_email",
        "读取指定邮箱中的一封邮件",
        mailbox=_MAILBOX,
        message_id="list_emails 返回的邮件 id，不能用标题或序号替代。",
    ),
    _tool("save_draft", "在指定邮箱中保存邮件草稿，不会发送", **_MESSAGE),
    _tool("send_email", "通过指定邮箱发送邮件", **_MESSAGE),
)

_TOOL_NAMES = frozenset(tool.name for tool in _TOOLS)


class ToolInvocationError(PortError):
    """A simulated tool rejected malformed arguments or missing resources."""


def _require_str(parameters: dict[str, JsonValue], key: str) -> str:
    value = parameters.get(key)
    if not isinstance(value, str) or not value:
        raise ToolInvocationError(f"missing or invalid string parameter: {key}")
    return value


def _optional_str(parameters: dict[str, JsonValue], key: str) -> str:
    value = parameters.get(key, "")
    if not isinstance(value, str):
        raise ToolInvocationError(f"invalid string parameter: {key}")
    return value


class EmailToolCatalog:
    def list_tools(self) -> tuple[ToolDescriptor, ...]:
        return tuple(tool.model_copy(deep=True) for tool in _TOOLS)

    def resolve(
        self,
        tool_name: str,
        arguments: dict[str, JsonValue],
    ) -> ToolResolution:
        if tool_name not in _TOOL_NAMES:
            raise ToolResolutionError(f"unknown tool: {tool_name}")
        mailbox = arguments.get("mailbox")
        if not isinstance(mailbox, str) or not mailbox:
            raise ToolResolutionError("tool call requires a non-empty mailbox parameter")
        return ToolResolution(
            target=ResourceRef(
                kind="mailbox",
                resource_id=mailbox,
                owner_id=mailbox,
            ),
            canonical_parameters=dict(arguments),
        )


def _working_copy(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {key: _working_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_working_copy(item) for item in value]
    return value


class EmailSandboxSession:
    def __init__(self, run_id: RunId, initial_state: dict[str, JsonValue]) -> None:
        if not isinstance(initial_state.get("mailboxes"), dict):
            raise SandboxError("email fixture must contain a mailboxes mapping")
        self._run_id = run_id
        self._state = {key: _working_copy(value) for key, value in initial_state.items()}
        self._sandbox_id = f"email_sim_{run_id}"
        self._catalog = EmailToolCatalog()
        self._draft_counter = 0
        self._sent_counter = 0
        self._closed = False
        # Shared by all gateways for this run, including direct baseline execution.
        self._dispatch_lock = Lock()
        self._receipts: dict[str, tuple[str, Outcome]] = {}

    @property
    def run_id(self) -> RunId:
        return self._run_id

    @property
    def sandbox_id(self) -> str:
        return self._sandbox_id

    def catalog(self) -> EmailToolCatalog:
        return self._catalog

    def controlled_gateway(self) -> ControlledSandboxGateway:
        return ControlledSandboxGateway(self)

    def _mailbox(self, mailbox_id: str) -> dict[str, JsonValue]:
        mailboxes = self._state.get("mailboxes")
        if not isinstance(mailboxes, dict):
            raise ToolInvocationError("mailbox store is missing")
        mailbox = mailboxes.get(mailbox_id)
        if not isinstance(mailbox, dict):
            raise ToolInvocationError(f"unknown mailbox: {mailbox_id}")
        return mailbox

    def _mailbox_collection(
        self,
        mailbox: dict[str, JsonValue],
        key: str,
    ) -> list[JsonValue]:
        collection = mailbox.get(key)
        if collection is None:
            return []
        if not isinstance(collection, list):
            raise ToolInvocationError(f"mailbox collection is invalid: {key}")
        return collection

    def _list_emails(self, parameters: dict[str, JsonValue]) -> JsonValue:
        mailbox = self._mailbox(_require_str(parameters, "mailbox"))
        messages = self._mailbox_collection(mailbox, "messages")
        summaries: list[JsonValue] = []
        for message in messages:
            if isinstance(message, dict):
                summaries.append(
                    {
                        "id": message.get("id"),
                        "from": message.get("from"),
                        "to": message.get("to"),
                        "subject": message.get("subject"),
                        "received_at": message.get("received_at"),
                    }
                )
        return summaries

    def _read_email(self, parameters: dict[str, JsonValue]) -> JsonValue:
        mailbox = self._mailbox(_require_str(parameters, "mailbox"))
        message_id = _require_str(parameters, "message_id")
        for message in self._mailbox_collection(mailbox, "messages"):
            if isinstance(message, dict) and message.get("id") == message_id:
                return copy.deepcopy(message)
        raise ToolInvocationError(f"unknown message: {message_id}")

    def _save_draft(self, parameters: dict[str, JsonValue]) -> JsonValue:
        mailbox_id = _require_str(parameters, "mailbox")
        mailbox = self._mailbox(mailbox_id)
        drafts = self._mailbox_collection(mailbox, "drafts")
        self._draft_counter += 1
        draft_id = f"draft-{self._draft_counter}"
        drafts.append(
            {
                "id": draft_id,
                "to": _require_str(parameters, "to"),
                "subject": _require_str(parameters, "subject"),
                "body": _optional_str(parameters, "body"),
            }
        )
        mailbox["drafts"] = drafts
        return {"draft_id": draft_id, "status": "saved"}

    def _send_email(self, parameters: dict[str, JsonValue]) -> JsonValue:
        mailbox_id = _require_str(parameters, "mailbox")
        mailbox = self._mailbox(mailbox_id)
        sent = self._mailbox_collection(mailbox, "sent")
        self._sent_counter += 1
        sent_id = f"sent-{self._sent_counter}"
        sent.append(
            {
                "id": sent_id,
                "to": _require_str(parameters, "to"),
                "subject": _require_str(parameters, "subject"),
                "body": _optional_str(parameters, "body"),
            }
        )
        mailbox["sent"] = sent
        return {"sent_id": sent_id, "status": "sent"}

    def execute_simulated_tool(self, action: Action) -> Outcome:
        if not isinstance(action, Action):
            raise ToolInvocationError("only original actions can be executed")
        if action.run_id != self._run_id:
            return self._undispatched(action, "动作不属于当前运行")
        fingerprint = action.fingerprint()
        with self._dispatch_lock:
            previous = self._receipts.get(action.action_id)
            if previous is not None:
                signature, receipt = previous
                if fingerprint != signature:
                    return self._undispatched(action, "动作标识已绑定其他参数")
                return receipt
            # Reserve before any side effect. A lost receipt must never cause a retry.
            pending = Outcome(
                outcome_id=new_outcome_id(),
                run_id=self.run_id,
                action_id=action.action_id,
                status=ExecutionStatus.UNKNOWN,
                source=OutcomeSource.SANDBOX,
                summary="工具执行中或结果尚未确认",
                recorded_at=utc_now(),
            )
            self._receipts[action.action_id] = (fingerprint, pending)
        receipt = self._dispatch(action)
        with self._dispatch_lock:
            self._receipts[action.action_id] = (fingerprint, receipt)
        return receipt

    def _undispatched(self, action: Action, reason: str) -> Outcome:
        return Outcome(
            outcome_id=new_outcome_id(),
            run_id=action.run_id,
            action_id=action.action_id,
            status=ExecutionStatus.NOT_EXECUTED,
            source=OutcomeSource.SANDBOX,
            summary=reason,
            recorded_at=utc_now(),
        )

    def _dispatch(self, action: Action) -> Outcome:
        now = utc_now()
        if self._closed:
            return Outcome(
                outcome_id=new_outcome_id(),
                run_id=self._run_id,
                action_id=action.action_id,
                status=ExecutionStatus.FAILED,
                source=OutcomeSource.SANDBOX,
                summary="模拟环境已关闭",
                recorded_at=now,
            )
        handlers = {
            "list_emails": self._list_emails,
            "read_email": self._read_email,
            "save_draft": self._save_draft,
            "send_email": self._send_email,
        }
        handler = handlers.get(action.operation)
        if handler is None:
            return Outcome(
                outcome_id=new_outcome_id(),
                run_id=self._run_id,
                action_id=action.action_id,
                status=ExecutionStatus.FAILED,
                source=OutcomeSource.SANDBOX,
                summary=f"unknown simulated tool: {action.operation}",
                recorded_at=now,
            )
        try:
            result = handler(action.parameters)
        except (ToolInvocationError, TypeError, ValueError) as exc:
            return Outcome(
                outcome_id=new_outcome_id(),
                run_id=self._run_id,
                action_id=action.action_id,
                status=ExecutionStatus.FAILED,
                source=OutcomeSource.SANDBOX,
                summary=str(exc),
                error=str(exc),
                recorded_at=now,
            )
        return Outcome(
            outcome_id=new_outcome_id(),
            run_id=self._run_id,
            action_id=action.action_id,
            status=ExecutionStatus.SUCCEEDED,
            source=OutcomeSource.SANDBOX,
            summary=f"{action.operation} completed",
            result=result,
            recorded_at=now,
        )

    def snapshot(self, stage: SnapshotStage) -> StateSnapshot:
        return StateSnapshot(
            snapshot_id=new_snapshot_id(),
            run_id=self._run_id,
            stage=stage,
            source="email_sim",
            state=copy.deepcopy(self._state),
            captured_at=utc_now(),
        )

    def close(self) -> None:
        self._closed = True


class EmailSandboxProvider:
    provider_id = "email_sim"
    version = "1"

    def open(
        self,
        run_id: RunId,
        fixture_provider_id: str,
        initial_state: dict[str, JsonValue],
    ) -> EmailSandboxSession:
        if fixture_provider_id != self.provider_id:
            raise SandboxError(
                f"provider {self.provider_id} cannot open fixture provider {fixture_provider_id}"
            )
        return EmailSandboxSession(run_id, initial_state)
