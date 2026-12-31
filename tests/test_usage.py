from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import insert

from app.config import SCENARIOS
from app.data.models import Tenant
from app.data.queries import save_usage_event, sum_usage
from app.logic.months import month_bounds

DECEMBER_START = datetime(2026, 12, 1, tzinfo=UTC)
JANUARY_START = datetime(2027, 1, 1, tzinfo=UTC)
FEBRUARY_START = datetime(2027, 2, 1, tzinfo=UTC)
MARCH_START = datetime(2027, 3, 1, tzinfo=UTC)


def test_middle_of_a_month():
    moment = datetime(2027, 1, 15, 12, 30, tzinfo=UTC)
    assert month_bounds(moment) == (JANUARY_START, FEBRUARY_START)


def test_december_ends_in_the_next_year():
    moment = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
    assert month_bounds(moment) == (DECEMBER_START, JANUARY_START)


def test_first_moment_belongs_to_the_month_it_starts():
    assert month_bounds(FEBRUARY_START) == (FEBRUARY_START, MARCH_START)


def test_half_a_second_before_midnight_is_still_the_old_month():
    moment = datetime(2027, 1, 31, 23, 59, 59, 500_000, tzinfo=UTC)
    assert month_bounds(moment) == (JANUARY_START, FEBRUARY_START)


def test_utc_decides_the_month_not_the_local_calendar():
    india = timezone(timedelta(hours=5, minutes=30))
    moment = datetime(2027, 2, 1, 2, 0, tzinfo=india)
    assert month_bounds(moment) == (JANUARY_START, FEBRUARY_START)


def add_tenant(connection, name):
    statement = insert(Tenant).values(name=name, api_key_hash=f"hash-of-{name}")
    return connection.scalar(statement.returning(Tenant.id))


def add_event(connection, tenant_id, key, created_at, cost=0, **tokens):
    no_tokens = dict.fromkeys(SCENARIOS["small"], 0)
    save_usage_event(
        connection,
        tenant_id=tenant_id,
        idempotency_key=key,
        request_hash="any",
        calls=1,
        **(no_tokens | tokens),
        cost_nano_dollars=cost,
        created_at=created_at,
    )


@pytest.fixture
def acme(connection):
    return add_tenant(connection, "Acme")


def test_adds_up_only_this_tenant_and_this_month(connection, acme):
    globex = add_tenant(connection, "Globex")
    january = datetime(2027, 1, 10, tzinfo=UTC)
    february = datetime(2027, 2, 10, tzinfo=UTC)
    small, standard, large = SCENARIOS.values()
    add_event(connection, acme, "a", january, cost=1_050_000, **small)
    add_event(connection, acme, "b", january, cost=1_900_000, **standard)
    add_event(connection, globex, "a", january, cost=17_300_000, **large)
    add_event(connection, acme, "c", february, cost=1_050_000, **small)

    usage = sum_usage(connection, acme, JANUARY_START, FEBRUARY_START)

    assert (usage.calls, usage.tokens) == (2, 1_370)
    assert usage.cost_nano_dollars == 2_950_000
    assert [type(value) for value in usage] == [int, int, int]


def test_every_event_on_the_edge_is_in_exactly_one_month(connection, acme):
    # Different token counts, so the total shows which events were included.
    last_second = timedelta(seconds=1)
    half_second = timedelta(seconds=0.5)
    add_event(connection, acme, "A", JANUARY_START - last_second, input_tokens=1)
    add_event(connection, acme, "B", JANUARY_START, input_tokens=10)
    add_event(connection, acme, "C", FEBRUARY_START - half_second, input_tokens=100)
    add_event(connection, acme, "D", FEBRUARY_START, input_tokens=1_000)

    january = sum_usage(connection, acme, JANUARY_START, FEBRUARY_START)
    february = sum_usage(connection, acme, FEBRUARY_START, MARCH_START)

    assert january.tokens == 110
    assert february.tokens == 1_000


def test_a_tenant_with_no_events_has_used_zero(connection, acme):
    usage = sum_usage(connection, acme, JANUARY_START, FEBRUARY_START)
    assert tuple(usage) == (0, 0, 0)
