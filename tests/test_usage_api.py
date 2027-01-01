from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.data.models import UsageEvent
from app.data.usage import record_usage
from app.logic.api_keys import generate_api_key
from app.logic.months import month_bounds


def save_usage(engine, tenant_id, key, scenario):
    with engine.begin() as connection:
        record_usage(
            connection, tenant_id=tenant_id, idempotency_key=key, scenario=scenario
        )


def test_adds_up_this_months_requests(client, engine, add_customer):
    globex, headers = add_customer("Globex", "Pro")
    for key in ("a", "b", "c"):
        save_usage(engine, globex, key, "small")

    response = client.get("/usage", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "plan": "Pro",
        "calls": {"used": 3, "limit": 50_000},
        "tokens": {"used": 60, "limit": 5_000_000},
        "cost_nano_dollars": 3_150_000,
    }


def test_new_customer_has_used_zero(client, add_customer):
    _, headers = add_customer("Acme", "Free")

    response = client.get("/usage", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "plan": "Free",
        "calls": {"used": 0, "limit": 1_000},
        "tokens": {"used": 0, "limit": 100_000},
        "cost_nano_dollars": 0,
    }


def test_last_month_and_other_customers_are_not_included(client, engine, add_customer):
    acme, acme_headers = add_customer("Acme", "Free")
    globex, globex_headers = add_customer("Globex", "Pro")
    save_usage(engine, acme, "this-month", "standard")
    save_usage(engine, globex, "this-month", "large")

    # Save one more event, then move it to the last second of last month.
    save_usage(engine, acme, "last-month", "large")
    this_month_start, _ = month_bounds(datetime.now(UTC))
    with engine.begin() as connection:
        connection.execute(
            update(UsageEvent)
            .where(UsageEvent.idempotency_key == "last-month")
            .values(created_at=this_month_start - timedelta(seconds=1))
        )

    acme_usage = client.get("/usage", headers=acme_headers).json()
    globex_usage = client.get("/usage", headers=globex_headers).json()

    assert acme_usage == {
        "plan": "Free",
        "calls": {"used": 1, "limit": 1_000},
        "tokens": {"used": 1_350, "limit": 100_000},
        "cost_nano_dollars": 1_900_000,
    }
    assert globex_usage == {
        "plan": "Pro",
        "calls": {"used": 1, "limit": 50_000},
        "tokens": {"used": 10_000, "limit": 5_000_000},
        "cost_nano_dollars": 17_300_000,
    }


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": generate_api_key()}])
def test_missing_or_wrong_key_gets_401(client, headers):
    assert client.get("/usage", headers=headers).status_code == 401
