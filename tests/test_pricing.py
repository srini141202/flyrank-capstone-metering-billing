import pytest

from app.config import SCENARIOS
from app.logic.pricing import calculate_cost

NO_USAGE = {
    "calls": 0,
    "input_tokens": 0,
    "cached_input_tokens": 0,
    "output_tokens": 0,
    "reasoning_tokens": 0,
}


# Expected costs are written out by hand, not calculated from the prices,
# so a wrong price in app/config.py also makes a test fail.
@pytest.mark.parametrize(
    ("scenario", "expected_cost"),
    [
        ("small", 1_050_000),
        ("standard", 1_900_000),
        ("large", 17_300_000),
    ],
)
def test_one_call_of_each_scenario_costs_the_approved_amount(scenario, expected_cost):
    assert calculate_cost(calls=1, **SCENARIOS[scenario]) == expected_cost


@pytest.mark.parametrize(
    ("category", "expected_cost"),
    [
        ("calls", 3_000_000),
        ("input_tokens", 3_000),
        ("cached_input_tokens", 300),
        ("output_tokens", 12_000),
        ("reasoning_tokens", 12_000),
    ],
)
def test_three_units_of_one_category_use_only_its_own_price(category, expected_cost):
    usage = {**NO_USAGE, category: 3}

    assert calculate_cost(**usage) == expected_cost


def test_hand_calculated_example():
    cost = calculate_cost(
        calls=1,
        input_tokens=500,
        cached_input_tokens=2_000,
        output_tokens=300,
        reasoning_tokens=100,
    )

    assert cost == 3_300_000


def test_no_usage_costs_nothing():
    assert calculate_cost(**NO_USAGE) == 0


def test_cost_is_a_whole_number():
    assert type(calculate_cost(calls=1, **SCENARIOS["standard"])) is int
