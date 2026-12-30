"""Single database steps: find, lock and save."""

from sqlalchemy import Connection, Row, insert, select

from app.data.models import Tenant, UsageEvent


def find_tenant_id(connection: Connection, api_key_hash: str) -> int | None:
    """Return the ID of the tenant with this key hash, or None if there is none."""
    return connection.scalar(
        select(Tenant.id).where(Tenant.api_key_hash == api_key_hash)
    )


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
