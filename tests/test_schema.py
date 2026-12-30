"""PostgreSQL itself must refuse bad data, even if the application has a bug."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError

from app.data.models import Plan, Subscription, Tenant, UsageEvent


def add_tenant(connection, name):
    statement = insert(Tenant).values(name=name, api_key_hash=f"hash-of-{name}")
    return connection.scalar(statement.returning(Tenant.id))


def free_plan_id(connection):
    return connection.scalar(select(Plan.id).where(Plan.name == "Free"))


def new_usage_event(tenant_id, **changes):
    values = {
        "tenant_id": tenant_id,
        "idempotency_key": "abc",
        "request_hash": "hash-of-request",
        "calls": 1,
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "output_tokens": 10,
        "reasoning_tokens": 0,
        "cost_nano_dollars": 1_050_000,
        "created_at": datetime(2026, 12, 30, tzinfo=UTC),
    }
    return insert(UsageEvent).values({**values, **changes})


def assert_refused(connection, statement, rule):
    """The save must fail, and it must fail because of this exact rule."""
    with pytest.raises(IntegrityError) as error:
        connection.execute(statement)

    assert error.value.orig.diag.constraint_name == rule


def test_migration_adds_the_approved_plans(connection):
    plans = connection.execute(
        select(Plan.name, Plan.call_limit, Plan.token_limit).order_by(Plan.id)
    )

    assert plans.all() == [("Free", 1_000, 100_000), ("Pro", 50_000, 5_000_000)]


def test_same_tenant_cannot_use_a_key_twice(connection):
    asha = add_tenant(connection, "Asha")
    connection.execute(new_usage_event(asha))

    assert_refused(
        connection,
        new_usage_event(asha),
        rule="uq_usage_events_tenant_id_idempotency_key",
    )


def test_two_tenants_can_use_the_same_key(connection):
    asha = add_tenant(connection, "Asha")
    ravi = add_tenant(connection, "Ravi")

    connection.execute(new_usage_event(asha))
    connection.execute(new_usage_event(ravi))

    assert connection.scalar(select(func.count()).select_from(UsageEvent)) == 2


@pytest.mark.parametrize(
    "column",
    [
        "calls",
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "cost_nano_dollars",
    ],
)
def test_amounts_cannot_be_negative(connection, column):
    asha = add_tenant(connection, "Asha")

    assert_refused(
        connection,
        new_usage_event(asha, **{column: -1}),
        rule=f"ck_usage_events_{column}_not_negative",
    )


def test_subscription_needs_a_tenant_that_exists(connection):
    statement = insert(Subscription).values(
        tenant_id=999, plan_id=free_plan_id(connection), status="active"
    )

    assert_refused(connection, statement, rule="fk_subscriptions_tenant_id")


def test_subscription_status_must_be_allowed(connection):
    statement = insert(Subscription).values(
        tenant_id=add_tenant(connection, "Asha"),
        plan_id=free_plan_id(connection),
        status="banana",
    )

    assert_refused(connection, statement, rule="ck_subscriptions_status_allowed")


def test_second_plan_called_free_is_refused(connection):
    statement = insert(Plan).values(
        name="Free",
        call_limit=1000,
        token_limit=100000
    )

    assert_refused(connection, statement, rule="uq_plans_name")