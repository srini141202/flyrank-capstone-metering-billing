from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.data.models import UsageEvent
from app.data.queries import find_tenant_id
from app.data.usage import record_usage
from app.logic.api_keys import hash_api_key
from app.logic.metering import classify_request
from scripts.seed import create_customer


def test_unused_key_is_a_new_request():
    assert classify_request(saved_hash=None, new_hash="111") == "new"


def test_same_key_and_same_contents_is_a_retry():
    assert classify_request(saved_hash="111", new_hash="111") == "retry"


def test_same_key_with_different_contents_is_a_conflict():
    assert classify_request(saved_hash="111", new_hash="222") == "conflict"


def add_tenant(connection, name):
    api_key = create_customer(connection, name, "Free")
    return find_tenant_id(connection, hash_api_key(api_key))


def count_events(connection):
    return connection.scalar(select(func.count()).select_from(UsageEvent))


@pytest.fixture
def acme(connection):
    return add_tenant(connection, "Acme")


def test_new_request_saves_one_complete_event(connection, acme):
    before = datetime.now(UTC)
    decision, event = record_usage(
        connection, tenant_id=acme, idempotency_key="abc", scenario="standard"
    )
    after = datetime.now(UTC)

    assert decision == "new"
    assert count_events(connection) == 1
    assert (event.tenant_id, event.idempotency_key) == (acme, "abc")
    assert event.calls == 1
    assert (event.input_tokens, event.cached_input_tokens) == (200, 1_000)
    assert (event.output_tokens, event.reasoning_tokens) == (100, 50)
    assert event.cost_nano_dollars == 1_900_000
    assert before <= event.created_at <= after


def test_retry_returns_the_original_event_even_after_a_price_rise(
    connection, acme, monkeypatch
):
    request = {"tenant_id": acme, "idempotency_key": "abc", "scenario": "small"}
    _, original = record_usage(connection, **request)
    monkeypatch.setattr("app.logic.pricing.PRICE_PER_CALL", 9_000_000)

    decision, event = record_usage(connection, **request)

    assert decision == "retry"
    assert event == original
    assert event.cost_nano_dollars == 1_050_000
    assert count_events(connection) == 1


def test_same_key_with_another_scenario_saves_nothing(connection, acme):
    record_usage(connection, tenant_id=acme, idempotency_key="abc", scenario="small")

    decision, _ = record_usage(
        connection, tenant_id=acme, idempotency_key="abc", scenario="large"
    )

    assert decision == "conflict"
    assert count_events(connection) == 1


def test_another_tenant_or_another_key_is_a_new_request(connection, acme):
    globex = add_tenant(connection, "Globex")
    requests = [(acme, "abc"), (globex, "abc"), (acme, "xyz")]

    for tenant_id, key in requests:
        decision, _ = record_usage(
            connection, tenant_id=tenant_id, idempotency_key=key, scenario="small"
        )
        assert decision == "new"

    assert count_events(connection) == 3
