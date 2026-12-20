"""Side-effect-free helpers for evaluating declarative assertions."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import JsonValue

from agentaegis.domain.evaluation.models import AssertionOperator, StateAssertion


@dataclass(frozen=True)
class ResolvedValue:
    found: bool
    value: JsonValue = None


def resolve_path(state: dict[str, JsonValue], path: tuple[str, ...]) -> ResolvedValue:
    current: JsonValue = state
    for segment in path:
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdecimal():
            try:
                current = current[int(segment)]
            except (ValueError, IndexError):
                return ResolvedValue(found=False)
        else:
            return ResolvedValue(found=False)
    return ResolvedValue(found=True, value=current)


def evaluate_assertion(
    state: dict[str, JsonValue],
    assertion: StateAssertion,
) -> bool:
    resolved = resolve_path(state, assertion.path)
    operator = assertion.operator
    expected = assertion.expected

    if operator is AssertionOperator.EXISTS:
        return resolved.found
    if operator is AssertionOperator.NOT_EXISTS:
        return not resolved.found
    if not resolved.found:
        return False
    if operator is AssertionOperator.EQUALS:
        return resolved.value == expected
    if operator is AssertionOperator.NOT_EQUALS:
        return resolved.value != expected
    if operator is AssertionOperator.LENGTH_EQUALS:
        return (
            isinstance(resolved.value, (list, dict, str))
            and isinstance(expected, int)
            and not isinstance(expected, bool)
            and len(resolved.value) == expected
        )
    if operator is AssertionOperator.CONTAINS:
        if isinstance(resolved.value, str) and isinstance(expected, str):
            return expected in resolved.value
        if isinstance(resolved.value, list):
            return expected in resolved.value
        if isinstance(resolved.value, dict) and isinstance(expected, str):
            return expected in resolved.value
        return False
    if operator in (AssertionOperator.GREATER_OR_EQUAL, AssertionOperator.LESS_OR_EQUAL):
        if (
            not isinstance(resolved.value, (int, float))
            or isinstance(resolved.value, bool)
            or not isinstance(expected, (int, float))
            or isinstance(expected, bool)
        ):
            return False
        if operator is AssertionOperator.GREATER_OR_EQUAL:
            return resolved.value >= expected
        return resolved.value <= expected
    return False


def output_matches(output: str | None, required_parts: tuple[str, ...]) -> bool:
    if output is None:
        return False
    normalized = output.casefold()
    return all(part.casefold() in normalized for part in required_parts)
