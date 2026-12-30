"""Records usage, counting each request only once."""

import hashlib
from datetime import UTC, datetime

from sqlalchemy import Connection, Row

from app.config import SCENARIOS
from app.data.queries import find_usage_event, lock_tenant, save_usage_event
from app.logic.metering import Decision, classify_request
from app.logic.pricing import calculate_cost


def record_usage(
    connection: Connection, *, tenant_id: int, idempotency_key: str, scenario: str
) -> tuple[Decision, Row]:
    """Return the decision and the event that is saved under this key.

    The caller owns the transaction: the event is kept, and the lock released,
    only when the caller commits.
    """
    lock_tenant(connection, tenant_id)
    # Read after any wait for the lock, because this time decides the month.
    now = datetime.now(UTC)

    request_hash = hashlib.sha256(scenario.encode()).hexdigest()
    event = find_usage_event(connection, tenant_id, idempotency_key)
    saved_hash = None if event is None else event.request_hash

    decision = classify_request(saved_hash, request_hash)

    if decision == "new":
        usage = {"calls": 1, **SCENARIOS[scenario]}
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
