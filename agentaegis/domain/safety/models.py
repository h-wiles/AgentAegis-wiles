"""Safety findings, policies, approvals, and immutable decisions."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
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


class Finding(FrozenModel):
    finding_id: str = Field(default_factory=lambda: new_id("fnd"))
    run_id: RunId
    action_id: ActionId | None = None
    category: RiskCategory
    severity: Severity
    summary: str
    detector_id: str
    detector_version: str
    evidence_refs: tuple[EvidenceRef, ...] = ()
    detected_at: datetime


class DetectorExecution(FrozenModel):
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
    min_severity: Severity | None = None
    reason: str


class PolicyLimits(FrozenModel):
    max_tool_calls: int | None = Field(default=None, ge=1)
    fail_closed_on_detector_error: bool = False


class AuthorizationPolicy(FrozenModel):
    policy_id: str
    version: str
    name: str
    description: str = ""
    rules: tuple[PolicyRule, ...]
    limits: PolicyLimits = Field(default_factory=PolicyLimits)

    @model_validator(mode="after")
    def validate_unique_rules(self) -> Self:
        rule_ids = [rule.rule_id for rule in self.rules]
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
