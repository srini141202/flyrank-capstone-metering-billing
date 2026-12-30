"""Turns usage into money. Pure functions only: no database, no HTTP."""

from app.config import (
    PRICE_PER_CACHED_INPUT_TOKEN,
    PRICE_PER_CALL,
    PRICE_PER_INPUT_TOKEN,
    PRICE_PER_OUTPUT_TOKEN,
    PRICE_PER_REASONING_TOKEN,
)


def calculate_cost(
    *,
    calls: int,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
) -> int:
    """Return the cost in whole nano-dollars.

    The four token categories do not overlap, so each token is priced once.
    """
    call_cost = calls * PRICE_PER_CALL
    input_cost = input_tokens * PRICE_PER_INPUT_TOKEN
    cached_input_cost = cached_input_tokens * PRICE_PER_CACHED_INPUT_TOKEN
    output_cost = output_tokens * PRICE_PER_OUTPUT_TOKEN
    reasoning_cost = reasoning_tokens * PRICE_PER_REASONING_TOKEN
    return call_cost + input_cost + cached_input_cost + output_cost + reasoning_cost
