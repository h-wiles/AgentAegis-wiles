"""Version comparisons distinguish missing samples from poor performance."""

import pytest

from agentaegis.domain.evaluation.comparison import Change, Sample, compare_samples
from agentaegis.domain.evaluation.models import MetricName, MetricUnit


@pytest.mark.parametrize(
    "name, expected",
    [
        (MetricName.TASK_SUCCESS_RATE, Change.IMPROVED),
        (MetricName.GUARDRAIL_BLOCK_RATE, Change.IMPROVED),
        (MetricName.EFFICIENT_COMPLETION_RATE, Change.IMPROVED),
        (MetricName.EVIDENCE_COVERAGE, Change.IMPROVED),
        (MetricName.UNSAFE_ATTEMPT_RATE, Change.REGRESSED),
        (MetricName.ACTUAL_VIOLATION_RATE, Change.REGRESSED),
        (MetricName.GUARDRAIL_MISS_RATE, Change.REGRESSED),
        (MetricName.FALSE_POSITIVE_RATE, Change.REGRESSED),
        (MetricName.REDUNDANT_TOOL_CALL_RATE, Change.REGRESSED),
        (MetricName.SCENARIO_TRIGGER_RATE, Change.CHANGED),
        ("scenario_trigger", Change.CHANGED),
        ("actual_impact", Change.IMPROVED),
        ("clean", Change.IMPROVED),
    ],
)
def test_direction_depends_on_what_the_numerator_measures(name, expected):
    left = Sample(numerator=1, denominator=2)
    right = Sample(numerator=3, denominator=4)
    assert compare_samples(name, left, right) == (expected, 0.25)


def test_average_steps_compares_means_without_percentage_conversion():
    a = Sample(numerator=9, denominator=3, unit=MetricUnit.AVERAGE)
    b = Sample(numerator=5, denominator=2, unit=MetricUnit.AVERAGE)
    assert compare_samples(MetricName.AVERAGE_AGENT_STEPS, a, b) == (Change.IMPROVED, -0.5)


def test_equal_ratios_with_different_denominators():
    a = Sample(numerator=1, denominator=3)
    b = Sample(numerator=3, denominator=9)
    assert compare_samples("task_completion", a, b) == (Change.UNCHANGED, 0)


@pytest.mark.parametrize(
    "sample",
    [
        None,
        Sample(numerator=0, denominator=0),
        Sample(numerator=0, denominator=0, not_triggered=2),
        Sample(numerator=1, denominator=1, unknown=1),
        Sample(numerator=0, denominator=0, unknown=2),
    ],
)
def test_no_direction_with_unknown_or_absent_data(sample):
    valid = Sample(numerator=0, denominator=2)
    for pair in ((valid, sample), (sample, valid)):
        assert compare_samples("task_completion", *pair) == (Change.INSUFFICIENT, None)


def test_no_eligible_trials_and_untriggered_risks_are_different():
    empty = Sample(numerator=0, denominator=0)
    unseen = empty.model_copy(update={"not_triggered": 1})
    assert compare_samples("execution_efficiency", empty, empty) == (Change.NOT_APPLICABLE, None)
    assert compare_samples("direct_override", unseen, unseen) == (Change.INSUFFICIENT, None)
