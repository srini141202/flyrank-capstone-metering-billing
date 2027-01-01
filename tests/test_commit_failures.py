"""Checks the reply when the connection breaks while an event is being saved."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event, text

from app.data.queries import lock_tenant
from app.data.usage import check_after_commit, record_usage
from tests.helpers import calls_used, generate


@pytest.fixture
def acme(add_customer):
    return add_customer("Acme", "Free")


@pytest.fixture
def at_commit(engine):
    """Plan an action that runs once, just before the app sends its next COMMIT."""
    actions = []

    def run(connection):
        if actions:
            actions.pop()(connection.connection.driver_connection)

    event.listen(engine, "commit", run)
    yield actions.append
    event.remove(engine, "commit", run)


def save_then_break(connection):
    connection.commit()
    connection.close()


def break_before_saving(connection):
    connection.close()


def test_event_that_was_saved_gets_its_original_reply(client, acme, at_commit):
    _, headers = acme
    at_commit(save_then_break)

    reply = generate(client, headers, "abc")

    assert reply.status_code == 200
    assert reply.json() == {
        "calls": 1,
        "total_tokens": 20,
        "cost_nano_dollars": 1_050_000,
    }
    assert calls_used(client, headers) == 1


def test_event_that_was_not_saved_gets_503(client, acme, at_commit):
    _, headers = acme
    at_commit(break_before_saving)

    reply = generate(client, headers, "abc")

    assert reply.status_code == 503
    assert reply.headers["Retry-After"] == "5"
    assert calls_used(client, headers) == 0


def test_check_that_cannot_finish_gets_504_and_a_retry_is_safe(
    client, engine, acme, at_commit, monkeypatch
):
    acme_id, headers = acme
    monkeypatch.setattr("app.data.queries.LOCK_TIMEOUT", "100ms")

    with engine.connect() as other:
        # If the check's limits break, this makes the test fail and not wait forever.
        other.execute(text("SET LOCAL transaction_timeout = '5s'"))

        def save_break_and_block(connection):
            save_then_break(connection)
            lock_tenant(other, acme_id)

        at_commit(save_break_and_block)
        unknown = generate(client, headers, "abc")

    assert unknown.status_code == 504
    assert "same Idempotency-Key" in unknown.json()["detail"]

    # It was saved after all, so the retry must not charge again.
    assert generate(client, headers, "abc").status_code == 200
    assert calls_used(client, headers) == 1


def test_key_taken_by_a_different_request_gets_422(client, engine, acme, at_commit):
    acme_id, headers = acme

    def break_and_let_another_request_in(connection):
        break_before_saving(connection)
        with engine.begin() as other:
            record_usage(
                other, tenant_id=acme_id, idempotency_key="abc", scenario="large"
            )

    at_commit(break_and_let_another_request_in)

    assert generate(client, headers, "abc").status_code == 422
    assert calls_used(client, headers) == 1


def test_commit_refused_by_postgresql_gets_503(client, acme, at_commit):
    _, headers = acme

    def break_a_rule_that_is_checked_at_commit(connection):
        connection.execute(
            "CREATE TEMP TABLE numbers "
            "(number int UNIQUE DEFERRABLE INITIALLY DEFERRED) ON COMMIT DROP"
        )
        connection.execute("INSERT INTO numbers VALUES (1), (1)")

    at_commit(break_a_rule_that_is_checked_at_commit)

    assert generate(client, headers, "abc").status_code == 503
    assert calls_used(client, headers) == 0


def test_check_waits_until_the_first_transaction_ends(engine, acme):
    acme_id, _ = acme
    request = {"tenant_id": acme_id, "idempotency_key": "abc", "scenario": "small"}

    with ThreadPoolExecutor() as threads, engine.connect() as first:
        record_usage(first, **request)

        check = threads.submit(check_after_commit, engine, **request)
        time.sleep(0.2)
        assert not check.done()

        first.commit()
        decision, event = check.result()

    assert decision == "retry"
    assert event.idempotency_key == "abc"
