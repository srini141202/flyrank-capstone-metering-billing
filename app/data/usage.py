"""Records usage: runs every check, then saves each allowed request once."""

import hashlib
import math
from datetime import UTC, datetime

from psycopg.errors import LockNotAvailable
from sqlalchemy import Connection, Engine, Row
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError

from app.config import SCENARIOS
from app.data.queries import (
    find_plan,
    find_usage_event,
    lock_tenant,
    save_usage_event,
    set_time_limits,
    sum_usage,
)
from app.logic.metering import Decision, classify_request
from app.logic.months import month_bounds
from app.logic.pricing import calculate_cost
from app.logic.quota import is_within_limits


class TenantBusy(Exception):
    """The wait for this tenant's lock was too long, so nothing was saved."""


class NothingSaved(Exception):
    """The request was stopped, and we know that its event was not saved."""

    def __init__(self):
        super().__init__(
            "The request was stopped before it finished. Nothing was saved. Please "
            "try again with the same Idempotency-Key."
        )


class ResultUnknown(Exception):
    """COMMIT may have been sent, and we could not check whether it worked."""

    def __init__(self):
        super().__init__(
            "We do not know whether this request was saved. Please try again with the "
            "same Idempotency-Key, so that you cannot be charged twice."
        )


class PaymentRequired(Exception):
    """The tenant's subscription payment has failed."""


class LimitReached(Exception):
    """The request does not fit this month's limits."""

    def __init__(self, message: str, seconds_until_reset: int):
        super().__init__(message)
        self.seconds_until_reset = seconds_until_reset


def hash_request(scenario: str) -> str:
    return hashlib.sha256(scenario.encode()).hexdigest()


def find_decision(
    connection: Connection, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row | None]:
    """Look for an event saved under this key, and compare it with this request."""
    event = find_usage_event(connection, tenant_id, idempotency_key)
    saved_hash = None if event is None else event.request_hash
    return classify_request(saved_hash, hash_request(scenario)), event


def record_usage(
    connection: Connection, *, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row]:
    """Return the decision and the event that is saved under this key.

    Raises TenantBusy if the lock is not free in time, and PaymentRequired or
    LimitReached if a new request is refused. The caller owns the transaction: the
    event is kept, and the lock released, only when it ends.
    """
    set_time_limits(connection)
    try:
        lock_tenant(connection, tenant_id)
    except OperationalError as error:
        if isinstance(error.orig, LockNotAvailable):
            raise TenantBusy(
                "Another request for this account is still running. Nothing was "
                "saved. Please try again with the same Idempotency-Key."
            ) from error
        raise

    # Read after any wait for the lock, because this time decides the month.
    now = datetime.now(UTC)

    decision, event = find_decision(connection, tenant_id, idempotency_key, scenario)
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
        request_hash=hash_request(scenario),
        **usage,
        cost_nano_dollars=calculate_cost(**usage),
        created_at=now,
    )
    return decision, event


def record_and_commit(
    engine: Engine, *, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row]:
    """Record usage in its own transaction, and find out whether it was saved.

    Raises what record_usage raises, NothingSaved, or ResultUnknown.
    """
    request = {
        "tenant_id": tenant_id,
        "idempotency_key": idempotency_key,
        "scenario": scenario,
    }
    with engine.connect() as connection:
        try:
            result = record_usage(connection, **request)
        except DBAPIError as error:
            # COMMIT was not sent yet, so a lost connection cannot have saved anything.
            if error.connection_invalidated:
                raise NothingSaved from error
            raise

        try:
            connection.commit()
            return result
        except DBAPIError as error:
            # The connection still works, so PostgreSQL itself refused the COMMIT.
            if not error.connection_invalidated:
                raise NothingSaved from error

    # The connection was lost during COMMIT, so we must look before we answer.
    return check_after_commit(engine, **request)


def check_after_commit(
    engine: Engine, *, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row]:
    """Find out whether a request was saved. This only looks; it never saves."""
    try:
        with engine.connect() as connection:
            set_time_limits(connection)
            # The first transaction holds this lock until it ends. Once we have the
            # lock, what we find is final.
            lock_tenant(connection, tenant_id)
            decision, event = find_decision(
                connection, tenant_id, idempotency_key, scenario
            )
    except SQLAlchemyError as error:
        raise ResultUnknown from error

    if decision == "new":
        raise NothingSaved
    return decision, event
