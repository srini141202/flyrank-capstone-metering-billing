"""Database searches."""

from sqlalchemy import Connection, select

from app.data.models import Tenant


def find_tenant_id(connection: Connection, api_key_hash: str) -> int | None:
    """Return the ID of the tenant with this key hash, or None if there is none."""
    return connection.scalar(
        select(Tenant.id).where(Tenant.api_key_hash == api_key_hash)
    )
