"""Small steps that several API tests share."""

from datetime import UTC, datetime

from app.data.queries import save_usage_event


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
