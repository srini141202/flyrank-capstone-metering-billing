"""The endpoints that customers can call."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.api.auth import get_tenant_id
from app.api.schemas import (
    GenerateReply,
    GenerateRequest,
    UsageReply,
    UsedAndLimit,
)
from app.config import BUSY_RETRY_SECONDS
from app.data.queries import find_plan, sum_usage
from app.data.usage import (
    LimitReached,
    NothingSaved,
    PaymentRequired,
    ResultUnknown,
    TenantBusy,
    record_and_commit,
)
from app.logic.months import month_bounds

router = APIRouter()


@router.get("/usage")
def read_usage(
    request: Request, tenant_id: Annotated[int, Depends(get_tenant_id)]
) -> UsageReply:
    """Show what the caller has used this month. Saves nothing, so needs no lock."""
    start, end = month_bounds(datetime.now(UTC))

    with request.app.state.engine.connect() as connection:
        plan = find_plan(connection, tenant_id)
        usage = sum_usage(connection, tenant_id, start, end)

    return UsageReply(
        plan=plan.name,
        calls=UsedAndLimit(used=usage.calls, limit=plan.call_limit),
        tokens=UsedAndLimit(used=usage.tokens, limit=plan.token_limit),
        cost_nano_dollars=usage.cost_nano_dollars,
    )


@router.post("/generate")
def generate(
    request: Request,
    tenant_id: Annotated[int, Depends(get_tenant_id)],
    idempotency_key: Annotated[str, Header(min_length=1, max_length=255)],
    body: GenerateRequest,
) -> GenerateReply:
    """Do one billable action, and charge for it only once per idempotency key."""
    try:
        decision, event = record_and_commit(
            request.app.state.engine,
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            scenario=body.scenario,
        )
    except (TenantBusy, NothingSaved) as error:
        raise HTTPException(
            status_code=503,
            detail=str(error),
            headers={"Retry-After": str(BUSY_RETRY_SECONDS)},
        ) from error
    except ResultUnknown as error:
        raise HTTPException(status_code=504, detail=str(error)) from error
    except PaymentRequired as error:
        raise HTTPException(status_code=402, detail=str(error)) from error
    except LimitReached as error:
        raise HTTPException(
            status_code=429,
            detail=str(error),
            headers={"Retry-After": str(error.seconds_until_reset)},
        ) from error

    if decision == "conflict":
        raise HTTPException(
            status_code=422,
            detail="This Idempotency-Key was already used for a different request",
        )

    return GenerateReply(
        calls=event.calls,
        total_tokens=event.input_tokens
        + event.cached_input_tokens
        + event.output_tokens
        + event.reasoning_tokens,
        cost_nano_dollars=event.cost_nano_dollars,
    )
