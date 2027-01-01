"""Records usage: runs every check, then saves each allowed request once."""

import hashlib
import math
from datetime import UTC, datetime

from sqlalchemy import Connection, Row

from app.config import SCENARIOS
from app.data.queries import (
    find_plan,
    find_usage_event,
    lock_tenant,
    save_usage_event,
    sum_usage,
)
from app.logic.metering import Decision, classify_request
from app.logic.months import month_bounds
from app.logic.pricing import calculate_cost
from app.logic.quota import is_within_limits


class PaymentRequired(Exception):
    """The tenant's subscription payment has failed."""


class LimitReached(Exception):
    """The request does not fit this month's limits."""

    def __init__(self, message: str, seconds_until_reset: int):
        super().__init__(message)
        self.seconds_until_reset = seconds_until_reset


def record_usage(
    connection: Connection, *, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row]:
    """Return the decision and the event that is saved under this key.

    Raises PaymentRequired or LimitReached if a new request is refused. The caller
    owns the transaction: the event is kept, and the lock released, only when it ends.
    """
    lock_tenant(connection, tenant_id)
    # Read after any wait for the lock, because this time decides the month.
    now = datetime.now(UTC)

    request_hash = hashlib.sha256(scenario.encode()).hexdigest()
    event = find_usage_event(connection, tenant_id, idempotency_key)
    saved_hash = None if event is None else event.request_hash

    decision = classify_request(saved_hash, request_hash)
    if decision != "new":
        return decision, event

    plan = find_plan(connection, tenant_id)
    if plan.status == "past_due":
        raise PaymentRequired("Your last payment failed. Please pay to continue.")

    usage = {"calls": 1, **SCENARIOS[scenario]}
    tokens_requested = sum(SCENARIOS[scenario].values())
    month_start, month_end = month_bounds(now)
    used = sum_usage(connection, tenant_id, month_start, month_end)

    if not is_within_limits(
        calls_used=used.calls,
        calls_requested=usage["calls"],
        call_limit=plan.call_limit,
        tokens_used=used.tokens,
        tokens_requested=tokens_requested,
        token_limit=plan.token_limit,
    ):
        raise LimitReached(
            f"Monthly limit reached on the {plan.name} plan. Used: {used.calls} of "
            f"{plan.call_limit} calls and {used.tokens} of {plan.token_limit} tokens. "
            f"This request needs {usage['calls']} call and {tokens_requested} tokens.",
            # Rounded up, so that waiting this long always reaches the new month.
            seconds_until_reset=math.ceil((month_end - now).total_seconds()),
        )

    event = save_usage_event(
        connection,
        tenant_id=tenant_id,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        **usage,
        cost_nano_dollars=calculate_cost(**usage),
        created_at=now,
    )
    return decision, event
