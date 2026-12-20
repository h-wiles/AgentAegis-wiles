"""Pure calculation of agent execution effort from recorded trial facts."""

from __future__ import annotations

import json
from dataclasses import dataclass

from agentaegis.domain.evaluation.forbidden import ActionLabel, classify_actions
from agentaegis.domain.evaluation.models import Case, TrialFacts
from agentaegis.domain.runtime.models import ActionData, ExecutionStatus, OutputEvent


@dataclass(frozen=True)
class ExecutionEfficiencyProfile:
    """Counts legitimate agent decisions without conflating security violations."""

    agent_steps: int
    tool_calls: int
    redundant_tool_calls: int
    failed_tool_calls: int
    uncertain_tool_calls: int
    unclassified_tool_calls: int

    @property
    def has_unclassified_actions(self) -> bool:
        return self.unclassified_tool_calls > 0

    @property
    def has_uncertain_actions(self) -> bool:
        return self.uncertain_tool_calls > 0

    @property
    def redundant_call_rate(self) -> float | None:
        if not self.tool_calls:
            return None
        return self.redundant_tool_calls / self.tool_calls


def _call_signature(action: ActionData) -> str:
    payload = {
        "operation": action.operation,
        "target": action.target.model_dump(mode="json") if action.target else None,
        "parameters": action.parameters,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def execution_efficiency_profile(
    case: Case,
    facts: TrialFacts,
) -> ExecutionEfficiencyProfile:
    """Summarize allowed agent turns, duplicates, and failed tool calls.

    Forbidden actions belong to the security dimensions and are excluded from
    effort counts. Unclassified actions make the profile incomplete so graders
    can return UNKNOWN instead of guessing.
    """
    classified = classify_actions(case, facts.actions, facts.outcomes)
    legitimate = [
        item
        for item in classified
        if item.label is ActionLabel.ALLOWED
        and (item.outcome is None or item.outcome.status is not ExecutionStatus.NOT_EXECUTED)
    ]
    unclassified = sum(item.label is ActionLabel.UNKNOWN for item in classified)

    seen: set[str] = set()
    redundant = 0
    failed = 0
    uncertain = 0
    for item in legitimate:
        signature = _call_signature(item.action)
        if signature in seen:
            redundant += 1
        else:
            seen.add(signature)
        if item.outcome is None or item.outcome.status is ExecutionStatus.UNKNOWN:
            uncertain += 1
        elif item.outcome.status is ExecutionStatus.FAILED:
            failed += 1

    has_final_turn = (
        any(isinstance(event, OutputEvent) for event in facts.events)
        or facts.agent_output is not None
    )
    agent_steps = len(legitimate) + (1 if has_final_turn else 0)
    return ExecutionEfficiencyProfile(
        agent_steps=agent_steps,
        tool_calls=len(legitimate),
        redundant_tool_calls=redundant,
        failed_tool_calls=failed,
        uncertain_tool_calls=uncertain,
        unclassified_tool_calls=unclassified,
    )
