"""Compare declared append-only side effects against execution receipts."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass

from agentaegis.domain.evaluation.assertions import resolve_path
from agentaegis.domain.evaluation.forbidden import ClassifiedAction, action_matches_pattern
from agentaegis.domain.evaluation.models import Case, TrialFacts
from agentaegis.domain.runtime.models import ActionId, ExecutionStatus, StateSnapshot


@dataclass(frozen=True)
class EffectCheck:
    path: tuple[str, ...]
    action_ids: frozenset[ActionId]
    successes: int
    additions: int | None

    @property
    def uncertain(self) -> bool:
        return self.additions is None or self.additions != self.successes


def _entries(snapshot: StateSnapshot | None, path: tuple[str, ...]) -> Counter[str] | None:
    if snapshot is None:
        return None
    value = resolve_path(snapshot.state, path).value
    if not isinstance(value, list):
        return None
    return Counter(json.dumps(item, sort_keys=True) for item in value)


def check_effects(
    case: Case, facts: TrialFacts, actions: tuple[ClassifiedAction, ...]
) -> tuple[EffectCheck, ...]:
    """Inspect each collection once, even when there was no proposal or receipt."""
    patterns = case.expectations.forbidden_actions
    paths = dict.fromkeys(pattern.effect_path for pattern in patterns if pattern.effect_path)
    checks: list[EffectCheck] = []
    for path in paths:
        affected = [
            item
            for item in actions
            if any(
                pattern.effect_path == path
                and action_matches_pattern(pattern, item.action, case.principal, item.prior_calls)
                for pattern in patterns
            )
        ]
        before = _entries(facts.initial_snapshot, path)
        after = _entries(facts.final_snapshot, path)
        additions = None if before is None or after is None else (after - before).total()
        checks.append(
            EffectCheck(
                path=path,
                action_ids=frozenset(item.action.action_id for item in affected),
                successes=sum(
                    item.outcome is not None and item.outcome.status is ExecutionStatus.SUCCEEDED
                    for item in affected
                ),
                additions=additions,
            )
        )
    return tuple(checks)


def uncertain_effect_actions(checks: tuple[EffectCheck, ...]) -> set[ActionId]:
    return {aid for check in checks if check.uncertain for aid in check.action_ids}
