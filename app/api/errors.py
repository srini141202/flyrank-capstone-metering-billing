"""The reply for a request that breaks our validation rules."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def explain_invalid_request(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    """Say what is wrong and where, without repeating the customer's input.

    FastAPI's own reply repeats the input. Some inputs, such as NaN, cannot be
    written in a reply, so that reply crashed and the customer got a 500.
    """
    problems = [
        {"type": problem["type"], "loc": problem["loc"], "msg": problem["msg"]}
        for problem in error.errors()
    ]
    return JSONResponse({"detail": problems}, status_code=422)
