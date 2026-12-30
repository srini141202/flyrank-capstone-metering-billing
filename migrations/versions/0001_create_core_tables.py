"""Create the core tables and add the Free and Pro plans.

Revision ID: 0001
Revises: none, this is the first migration
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    plans = op.create_table(
        "plans",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("call_limit", sa.BigInteger(), nullable=False),
        sa.Column("token_limit", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_plans"),
        sa.UniqueConstraint("name", name="uq_plans_name"),
    )

    op.create_table(
        "tenants",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("api_key_hash", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
        sa.UniqueConstraint("api_key_hash", name="uq_tenants_api_key_hash"),
    )

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_subscriptions"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_subscriptions_tenant_id"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["plans.id"], name="fk_subscriptions_plan_id"
        ),
        sa.UniqueConstraint("tenant_id", name="uq_subscriptions_tenant_id"),
        sa.CheckConstraint(
            "status IN ('active', 'past_due')",
            name=op.f("ck_subscriptions_status_allowed"),
        ),
    )

    op.create_table(
        "usage_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("calls", sa.BigInteger(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cached_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("reasoning_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_nano_dollars", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_usage_events"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_usage_events_tenant_id"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_usage_events_tenant_id_idempotency_key",
        ),
        sa.CheckConstraint(
            "calls >= 0", name=op.f("ck_usage_events_calls_not_negative")
        ),
        sa.CheckConstraint(
            "input_tokens >= 0", name=op.f("ck_usage_events_input_tokens_not_negative")
        ),
        sa.CheckConstraint(
            "cached_input_tokens >= 0",
            name=op.f("ck_usage_events_cached_input_tokens_not_negative"),
        ),
        sa.CheckConstraint(
            "output_tokens >= 0",
            name=op.f("ck_usage_events_output_tokens_not_negative"),
        ),
        sa.CheckConstraint(
            "reasoning_tokens >= 0",
            name=op.f("ck_usage_events_reasoning_tokens_not_negative"),
        ),
        sa.CheckConstraint(
            "cost_nano_dollars >= 0",
            name=op.f("ck_usage_events_cost_nano_dollars_not_negative"),
        ),
    )
    op.create_index(
        "ix_usage_events_tenant_id_created_at",
        "usage_events",
        ["tenant_id", "created_at"],
    )

    op.bulk_insert(
        plans,
        [
            {"name": "Free", "call_limit": 1_000, "token_limit": 100_000},
            {"name": "Pro", "call_limit": 50_000, "token_limit": 5_000_000},
        ],
    )


def downgrade() -> None:
    # The opposite order: tables that point to others go first.
    op.drop_table("usage_events")
    op.drop_table("subscriptions")
    op.drop_table("tenants")
    op.drop_table("plans")
