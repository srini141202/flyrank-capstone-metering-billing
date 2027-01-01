"""Single database steps: find, lock, save and add up."""

from datetime import datetime

from sqlalchemy import BigInteger, Connection, Row, cast, func, insert, select, text

from app.config import LOCK_TIMEOUT, TRANSACTION_TIMEOUT
from app.data.models import Plan, Subscription, Tenant, UsageEvent


def find_tenant_id(connection: Connection, api_key_hash: str) -> int | None:
    """Return the ID of the tenant with this key hash, or None if there is none."""
    return connection.scalar(
        select(Tenant.id).where(Tenant.api_key_hash == api_key_hash)
    )


def find_plan(connection: Connection, tenant_id: int) -> Row:
    """Return this tenant's plan, limits and payment status. Every tenant has one."""
    return connection.execute(
        select(Plan.name, Plan.call_limit, Plan.token_limit, Subscription.status)
        .join(Subscription, Subscription.plan_id == Plan.id)
        .where(Subscription.tenant_id == tenant_id)
    ).one()


def set_time_limits(connection: Connection) -> None:
    """Limit this transaction only. LOCAL means the limits end when it does."""
    connection.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    connection.execute(text(f"SET LOCAL transaction_timeout = '{TRANSACTION_TIMEOUT}'"))


def lock_tenant(connection: Connection, tenant_id: int) -> None:
    """Make this tenant's other requests wait until our transaction ends."""
    connection.execute(
        select(Tenant.id).where(Tenant.id == tenant_id).with_for_update()
    )


def find_usage_event(
    connection: Connection, tenant_id: int, idempotency_key: str
) -> Row | None:
    """Return the event this tenant saved under this key, or None."""
    return connection.execute(
        select(UsageEvent).where(
            UsageEvent.tenant_id == tenant_id,
            UsageEvent.idempotency_key == idempotency_key,
        )
    ).one_or_none()


def save_usage_event(connection: Connection, **values) -> Row:
    """Save one event and return it."""
    return connection.execute(
        insert(UsageEvent).values(**values).returning(UsageEvent)
    ).one()


def sum_usage(
    connection: Connection, tenant_id: int, start: datetime, end: datetime
) -> Row:
    """Add up one tenant's usage. start is included and end is not."""

    def total(column):
        # SUM gives NULL when there are no events, so use 0. The cast returns an
        # int, because PostgreSQL's SUM of a BIGINT is a decimal.
        return cast(func.coalesce(func.sum(column), 0), BigInteger)

    tokens = (
        UsageEvent.input_tokens
        + UsageEvent.cached_input_tokens
        + UsageEvent.output_tokens
        + UsageEvent.reasoning_tokens
    )
    return connection.execute(
        select(
            total(UsageEvent.calls).label("calls"),
            total(tokens).label("tokens"),
            total(UsageEvent.cost_nano_dollars).label("cost_nano_dollars"),
        ).where(
            UsageEvent.tenant_id == tenant_id,
            UsageEvent.created_at >= start,
            UsageEvent.created_at < end,
        )
    ).one()
