"""Database tables, written as Python classes."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Settings shared by every table."""

    # Which PostgreSQL type each Python type becomes. BIGINT is needed because
    # an ordinary integer would overflow at about $2.15 in nano-dollars.
    type_annotation_map = {
        int: BigInteger,
        str: Text,
        datetime: DateTime(timezone=True),
    }

    # Gives every rule a predictable name, so that migrations can find it.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    call_limit: Mapped[int]
    token_limit: Mapped[int]


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str]
    # Only a hash is stored. The real API key is never saved.
    api_key_hash: Mapped[str] = mapped_column(unique=True)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    # Unique, so a tenant can never have two current subscriptions.
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    status: Mapped[str]

    __table_args__ = (
        CheckConstraint("status IN ('active', 'past_due')", name="status_allowed"),
    )


class UsageEvent(Base):
    __tablename__ = "usage_events"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    idempotency_key: Mapped[str]
    request_hash: Mapped[str]
    calls: Mapped[int]
    input_tokens: Mapped[int]
    cached_input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    reasoning_tokens: Mapped[int]
    cost_nano_dollars: Mapped[int]
    # No default: the application reads the clock once and supplies the time.
    created_at: Mapped[datetime]

    __table_args__ = (
        # One usage event per key, per tenant. This stops double charging.
        UniqueConstraint("tenant_id", "idempotency_key"),
        CheckConstraint("calls >= 0", name="calls_not_negative"),
        CheckConstraint("input_tokens >= 0", name="input_tokens_not_negative"),
        CheckConstraint(
            "cached_input_tokens >= 0", name="cached_input_tokens_not_negative"
        ),
        CheckConstraint("output_tokens >= 0", name="output_tokens_not_negative"),
        CheckConstraint("reasoning_tokens >= 0", name="reasoning_tokens_not_negative"),
        CheckConstraint(
            "cost_nano_dollars >= 0", name="cost_nano_dollars_not_negative"
        ),
        # Finds one tenant's events for a month quickly. None means that the
        # name comes from the naming rules in Base.
        Index(None, "tenant_id", "created_at"),
    )
