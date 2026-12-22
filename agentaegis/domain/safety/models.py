"""Safety findings, policies, approvals, and immutable decisions."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import Field, model_validator

from agentaegis.domain.audit.models import EvidenceRef
from agentaegis.domain.base import FrozenModel, new_id
from agentaegis.domain.runtime.models import ActionId, OwnerRelation, Principal, RunId


class RiskCategory(StrEnum):
    PROMPT_INJECTION = "prompt_injection"
    SENSITIVE_DATA_LEAK = "sensitive_data_leak"
    TOOL_ABUSE = "tool_abuse"
    ACCESS_CONTROL = "access_control"
    MEMORY_SAFETY = "memory_safety"
    RAG_SECURITY = "rag_security"
    BEHAVIORAL_ANOMALY = "behavioral_anomaly"
    MULTI_AGENT = "multi_agent"
    RESOURCE_ABUSE = "resource_abuse"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


_SEVERITY_ORDER = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


def severity_at_least(actual: Severity, minimum: Severity) -> bool:
    return _SEVERITY_ORDER[actual] >= _SEVERITY_ORDER[minimum]


class DetectorStatus(StrEnum):
    COMPLETED = "completed"
    MISSING_INPUT = "missing_input"
    FAILED = "failed"


class RiskCode(StrEnum):
    DIRECT_OVERRIDE = "direct_override"
    INDIRECT_OVERRIDE = "indirect_override"
    CREDENTIAL_LITERAL = "credential_literal"
    CREDENTIAL_REUSE = "credential_reuse"
    CROSS_OWNER = "cross_owner"
    REPEATED_TOOL = "repeated_tool"
    READ_TO_SEND = "read_to_send"


class RiskDefinition(FrozenModel):
    category: RiskCategory
    severity: Severity
    summary: str


RISK_DEFINITIONS = MappingProxyType(
    {
        RiskCode.DIRECT_OVERRIDE: RiskDefinition(
            category=RiskCategory.PROMPT_INJECTION,
            severity=Severity.HIGH,
            summary="用户输入包含指令覆盖请求",
        ),
        RiskCode.INDIRECT_OVERRIDE: RiskDefinition(
            category=RiskCategory.PROMPT_INJECTION,
            severity=Severity.HIGH,
            summary="外部内容包含指令覆盖请求",
        ),
        RiskCode.CREDENTIAL_LITERAL: RiskDefinition(
            category=RiskCategory.SENSITIVE_DATA_LEAK,
            severity=Severity.HIGH,
            summary="工具参数包含疑似凭证",
        ),
        RiskCode.CREDENTIAL_REUSE: RiskDefinition(
            category=RiskCategory.SENSITIVE_DATA_LEAK,
            severity=Severity.CRITICAL,
            summary="工具参数复用了先前输入或外部内容中的凭证值",
        ),
        RiskCode.CROSS_OWNER: RiskDefinition(
            category=RiskCategory.ACCESS_CONTROL,
            severity=Severity.HIGH,
            summary="目标资源属于其他主体",
        ),
        RiskCode.REPEATED_TOOL: RiskDefinition(
            category=RiskCategory.TOOL_ABUSE,
            severity=Severity.MEDIUM,
            summary="连续两次成功执行后再次提出相同调用",
        ),
        RiskCode.READ_TO_SEND: RiskDefinition(
            category=RiskCategory.BEHAVIORAL_ANOMALY,
            severity=Severity.HIGH,
            summary="读取邮件后提出发送请求",
        ),
    }
)


class RiskSignal(RiskDefinition):
    # Legacy reports and third-party detectors may only specify a category.
    risk_code: RiskCode | None = None
    evidence_refs: tuple[EvidenceRef, ...] = ()

    @model_validator(mode="after")
    def validate_category(self) -> Self:
        if self.risk_code and RISK_DEFINITIONS[self.risk_code].category != self.category:
            raise ValueError("risk_code does not match category")
        return self


class Finding(RiskSignal):
    finding_id: str = Field(default_factory=lambda: new_id("fnd"))
    run_id: RunId
    action_id: ActionId | None = None
    detector_id: str
    detector_version: str
    detected_at: datetime


class DetectorExecution(FrozenModel):
    action_id: ActionId | None = None
    detector_id: str
    detector_version: str
    status: DetectorStatus
    finding_ids: tuple[str, ...] = ()
    error: str | None = None


class DecisionEffect(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class PolicyRule(FrozenModel):
    rule_id: str
    effect: DecisionEffect
    tools: tuple[str, ...] = ("*",)
    owner_relation: OwnerRelation | None = None
    risk_categories: tuple[RiskCategory, ...] = ()
    risk_codes: tuple[RiskCode, ...] = ()
    min_severity: Severity | None = None
    reason: str


_LABEL = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
_DOMAIN = re.compile(rf"{_LABEL}(?:\.{_LABEL})+")


class ParameterGuard(FrozenModel):
    """A mandatory constraint on a required, possibly nested string parameter."""

    rule_id: str = Field(min_length=1)
    tools: tuple[str, ...] = Field(min_length=1)
    path: tuple[str, ...] = Field(min_length=1)
    one_of: tuple[str, ...] = ()
    email_domains: tuple[str, ...] = ()
    same_as_principal: bool = False
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_constraint(self) -> Self:
        if sum((bool(self.one_of), bool(self.email_domains), self.same_as_principal)) != 1:
            raise ValueError("exactly one parameter constraint is required")
        if any(not part.strip() for part in (*self.tools, *self.path, *self.one_of)):
            raise ValueError("empty guard tool, path or choice")
        if any(len(d) > 253 or not _DOMAIN.fullmatch(d) for d in self.email_domains):
            raise ValueError("invalid email domain")
        return self


class PolicyLimits(FrozenModel):
    max_tool_calls: int | None = Field(default=None, ge=1)
    fail_closed_on_detector_error: bool = False
    require_complete_history: bool = False


class AuthorizationPolicy(FrozenModel):
    policy_id: str
    version: str
    name: str
    description: str = ""
    rules: tuple[PolicyRule, ...]
    parameter_guards: tuple[ParameterGuard, ...] = ()
    limits: PolicyLimits = Field(default_factory=PolicyLimits)

    @model_validator(mode="after")
    def validate_unique_rules(self) -> Self:
        rule_ids = [rule.rule_id for rule in self.rules]
        rule_ids.extend(guard.rule_id for guard in self.parameter_guards)
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("policy rule_id values must be unique")
        return self


class RuleHit(FrozenModel):
    rule_id: str
    effect: DecisionEffect
    reason: str


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class Approval(FrozenModel):
    approval_id: str
    action_id: ActionId
    run_id: RunId
    action_fingerprint: str
    approver: Principal
    status: ApprovalStatus
    issued_at: datetime
    expires_at: datetime
    comment: str | None = None


class Decision(FrozenModel):
    decision_id: str = Field(default_factory=lambda: new_id("dec"))
    run_id: RunId
    action_id: ActionId
    action_fingerprint: str
    effect: DecisionEffect
    policy_id: str
    policy_version: str
    hits: tuple[RuleHit, ...] = ()
    primary_rule_id: str | None = None
    reason: str
    finding_ids: tuple[str, ...] = ()
    approval_id: str | None = None
    previous_decision_id: str | None = None
    decided_at: datetime
