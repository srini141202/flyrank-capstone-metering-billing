"""Decides whether a request fits a plan's monthly limits. No database, no HTTP."""


def is_within_limits(
    *,
    calls_used: int,
    calls_requested: int,
    call_limit: int,
    tokens_used: int,
    tokens_requested: int,
    token_limit: int,
) -> bool:
    """Return True if the request fits both limits, even if it reaches one exactly."""
    return (
        calls_used + calls_requested <= call_limit
        and tokens_used + tokens_requested <= token_limit
    )
