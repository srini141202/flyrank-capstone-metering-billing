"""Checks that a stuck request cannot block a customer forever."""

import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.data.queries import lock_tenant, sum_usage
from app.data.usage import record_usage
from tests.helpers import calls_used, generate


@pytest.fixture
def acme(add_customer):
    return add_customer("Acme", "Free")


def test_waiting_too_long_for_the_lock_gets_503(
    client, engine, acme, add_customer, monkeypatch
):
    acme_id, acme_headers = acme
    _, globex_headers = add_customer("Globex", "Pro")
    monkeypatch.setattr("app.data.queries.LOCK_TIMEOUT", "100ms")

    # Another request holds Acme's lock and does not finish.
    with engine.begin() as stuck:
        # If the code's limits break, this makes the test fail and not wait forever.
        stuck.execute(text("SET LOCAL transaction_timeout = '5s'"))
        lock_tenant(stuck, acme_id)
        refused = generate(client, acme_headers, "abc")
        other_customer = generate(client, globex_headers, "abc")

    assert refused.status_code == 503
    assert refused.headers["Retry-After"] == "5"
    assert "Nothing was saved" in refused.json()["detail"]
    assert other_customer.status_code == 200
    assert calls_used(client, acme_headers) == 0

    # The lock is free again, so the same key now works.
    assert generate(client, acme_headers, "abc").status_code == 200
    assert calls_used(client, acme_headers) == 1


def test_stuck_request_is_ended_and_the_lock_is_released(
    client, engine, acme, monkeypatch
):
    acme_id, headers = acme
    monkeypatch.setattr("app.data.queries.TRANSACTION_TIMEOUT", "200ms")

    with engine.connect() as stuck:
        # As above, this makes the test fail and not wait forever.
        stuck.execute(text("SET LOCAL idle_in_transaction_session_timeout = '5s'"))
        record_usage(stuck, tenant_id=acme_id, idempotency_key="a", scenario="small")
        time.sleep(0.4)  # stuck after saving, but before COMMIT

        assert generate(client, headers, "b").status_code == 200
        with pytest.raises(DBAPIError):
            stuck.commit()
        stuck.invalidate()

    assert calls_used(client, headers) == 1


def test_request_that_gets_stuck_gets_503(client, acme, monkeypatch):
    _, headers = acme

    def stuck_sum_usage(*args):
        time.sleep(0.4)
        return sum_usage(*args)

    with monkeypatch.context() as patch:
        patch.setattr("app.data.queries.TRANSACTION_TIMEOUT", "200ms")
        patch.setattr("app.data.usage.sum_usage", stuck_sum_usage)
        stopped = generate(client, headers, "abc")

    assert stopped.status_code == 503
    assert stopped.headers["Retry-After"] == "5"
    assert "Nothing was saved" in stopped.json()["detail"]
    assert calls_used(client, headers) == 0

    # Nothing is stuck now, so the same key works.
    assert generate(client, headers, "abc").status_code == 200
    assert calls_used(client, headers) == 1


def test_approved_limits_apply_only_to_the_metering_transaction(engine, acme):
    acme_id, _ = acme

    def limits(connection):
        names = ("lock_timeout", "transaction_timeout")
        return [connection.scalar(text(f"SHOW {name}")) for name in names]

    with engine.connect() as connection:
        record_usage(
            connection, tenant_id=acme_id, idempotency_key="abc", scenario="small"
        )
        assert limits(connection) == ["2s", "5s"]
        connection.commit()
        assert limits(connection) == ["0", "0"]
