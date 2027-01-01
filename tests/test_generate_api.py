from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import update

from app.api.schemas import GenerateRequest
from app.config import SCENARIOS
from app.data.models import Subscription
from app.data.queries import save_usage_event
from app.logic.months import month_bounds


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_scenario_is_accepted(name):
    assert GenerateRequest(scenario=name).scenario == name


@pytest.mark.parametrize(
    "body",
    [
        {"scenario": "huge"},
        {},
        {"scenario": "large", "input_tokens": 1},
    ],
    ids=["unknown scenario", "missing scenario", "extra box"],
)
def test_invalid_request_is_refused(body):
    with pytest.raises(ValidationError):
        GenerateRequest(**body)


@pytest.fixture
def acme(add_customer):
    """A customer on the Free plan: their tenant ID and their API key header."""
    return add_customer("Acme", "Free")


def generate(client, headers, key, scenario="small"):
    return client.post(
        "/generate",
        headers={**headers, "Idempotency-Key": key},
        json={"scenario": scenario},
    )


def calls_used(client, headers):
    return client.get("/usage", headers=headers).json()["calls"]["used"]


def add_earlier_usage(engine, tenant_id, calls, tokens):
    """One large event stands in for many requests made earlier this month."""
    with engine.begin() as connection:
        save_usage_event(
            connection,
            tenant_id=tenant_id,
            idempotency_key="earlier",
            request_hash="any",
            calls=calls,
            input_tokens=tokens,
            cached_input_tokens=0,
            output_tokens=0,
            reasoning_tokens=0,
            cost_nano_dollars=0,
            created_at=datetime.now(UTC),
        )


def set_status(engine, tenant_id, status):
    with engine.begin() as connection:
        connection.execute(
            update(Subscription)
            .where(Subscription.tenant_id == tenant_id)
            .values(status=status)
        )


def test_new_request_is_charged_and_appears_in_usage(client, acme):
    _, headers = acme

    response = generate(client, headers, "abc", "standard")

    assert response.status_code == 200
    assert response.json() == {
        "calls": 1,
        "total_tokens": 1_350,
        "cost_nano_dollars": 1_900_000,
    }
    assert client.get("/usage", headers=headers).json() == {
        "plan": "Free",
        "calls": {"used": 1, "limit": 1_000},
        "tokens": {"used": 1_350, "limit": 100_000},
        "cost_nano_dollars": 1_900_000,
    }


def test_retry_gets_the_same_reply_and_is_not_charged_again(client, acme):
    _, headers = acme
    first = generate(client, headers, "abc")

    retry = generate(client, headers, "abc")

    assert (retry.status_code, retry.json()) == (200, first.json())
    assert calls_used(client, headers) == 1


def test_same_key_for_a_different_request_gets_422(client, acme):
    _, headers = acme
    generate(client, headers, "abc", "small")

    response = generate(client, headers, "abc", "large")

    assert response.status_code == 422
    assert "already used" in response.json()["detail"]
    assert calls_used(client, headers) == 1


@pytest.mark.parametrize(
    ("extra_headers", "body"),
    [
        ({"Idempotency-Key": "abc"}, {"scenario": "huge"}),
        ({"Idempotency-Key": "abc"}, {"scenario": "large", "input_tokens": 1}),
        ({}, {"scenario": "small"}),
        ({"Idempotency-Key": ""}, {"scenario": "small"}),
        ({"Idempotency-Key": "a" * 256}, {"scenario": "small"}),
    ],
    ids=["unknown scenario", "extra box", "no key", "empty key", "very long key"],
)
def test_invalid_request_gets_422_and_is_not_charged(
    client, acme, extra_headers, body
):
    _, headers = acme

    response = client.post("/generate", headers=headers | extra_headers, json=body)

    assert response.status_code == 422
    assert calls_used(client, headers) == 0


def test_wrong_api_key_gets_401_even_if_the_request_is_invalid(client):
    response = generate(client, {"X-API-Key": "wrong"}, "abc", "huge")
    assert response.status_code == 401


def test_free_plan_allows_call_1000_and_refuses_call_1001(client, engine, acme):
    tenant_id, headers = acme
    add_earlier_usage(engine, tenant_id, calls=999, tokens=19_980)

    assert generate(client, headers, "call-1000").status_code == 200
    refused = generate(client, headers, "call-1001")

    assert refused.status_code == 429
    assert "1000 of 1000 calls" in refused.json()["detail"]
    assert calls_used(client, headers) == 1_000


def test_token_limit_gets_429_while_calls_are_left(client, engine, acme):
    tenant_id, headers = acme
    add_earlier_usage(engine, tenant_id, calls=9, tokens=90_000)

    assert generate(client, headers, "exactly-full", "large").status_code == 200
    refused = generate(client, headers, "too-many", "small")

    assert refused.status_code == 429
    assert "100000 of 100000 tokens" in refused.json()["detail"]
    assert calls_used(client, headers) == 10


def test_429_says_how_many_seconds_until_next_month(client, engine, acme):
    tenant_id, headers = acme
    add_earlier_usage(engine, tenant_id, calls=1_000, tokens=0)

    refused = generate(client, headers, "abc")

    now = datetime.now(UTC)
    seconds_left = (month_bounds(now)[1] - now).total_seconds()
    assert int(refused.headers["Retry-After"]) == pytest.approx(seconds_left, abs=5)


def test_failed_payment_gets_402_even_when_the_limit_is_used_up(client, engine, acme):
    tenant_id, headers = acme
    add_earlier_usage(engine, tenant_id, calls=1_000, tokens=0)
    set_status(engine, tenant_id, "past_due")

    response = generate(client, headers, "abc")

    assert response.status_code == 402
    assert "payment" in response.json()["detail"]
    assert calls_used(client, headers) == 1_000


def test_retry_still_works_after_the_limit_and_a_failed_payment(client, engine, acme):
    tenant_id, headers = acme
    first = generate(client, headers, "abc")
    add_earlier_usage(engine, tenant_id, calls=999, tokens=0)
    set_status(engine, tenant_id, "past_due")

    retry = generate(client, headers, "abc")

    assert (retry.status_code, retry.json()) == (200, first.json())
    assert calls_used(client, headers) == 1_000


def test_refused_key_can_be_used_again_after_paying(client, engine, acme):
    tenant_id, headers = acme
    set_status(engine, tenant_id, "past_due")
    assert generate(client, headers, "abc").status_code == 402

    set_status(engine, tenant_id, "active")

    assert generate(client, headers, "abc").status_code == 200
    assert calls_used(client, headers) == 1
