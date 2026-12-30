"""Works out which tenant is calling. Every protected route depends on this."""

from typing import Annotated

from fastapi import Header, HTTPException, Request

from app.data.queries import find_tenant_id
from app.logic.api_keys import hash_api_key


def get_tenant_id(
    request: Request,
    # Optional here, so that a missing key gets our 401 and not FastAPI's 422.
    x_api_key: Annotated[str | None, Header()] = None,
) -> int:
    """Return the caller's tenant ID, or stop the request with 401."""
    if x_api_key is None:
        raise HTTPException(status_code=401, detail="API key missing")

    key_hash = hash_api_key(x_api_key)

    # The connection is given back before the route starts its own work.
    with request.app.state.engine.connect() as connection:
        tenant_id = find_tenant_id(connection, key_hash)

    if tenant_id is None:
        raise HTTPException(status_code=401, detail="API key not recognised")

    return tenant_id
