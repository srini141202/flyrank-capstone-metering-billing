from typing import Annotated

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert

from app.api.auth import get_tenant_id
from app.data.models import Tenant
from app.logic.api_keys import generate_api_key, hash_api_key
from app.main import create_app


@pytest.fixture
def client(engine):
    """The real app, plus one small protected route that exists only in tests."""
    app = create_app(engine)

    @app.get("/whoami")
    def whoami(tenant_id: Annotated[int, Depends(get_tenant_id)]):
        return {"tenant_id": tenant_id}

    return TestClient(app)


@pytest.fixture
def add_tenant(engine):
    """Save tenants for one test, then delete them.

    They must really be saved, because the app uses its own connection.
    """
    tenant_ids = []

    def add(name, api_key):
        statement = insert(Tenant).values(name=name, api_key_hash=hash_api_key(api_key))
        with engine.begin() as connection:
            tenant_id = connection.scalar(statement.returning(Tenant.id))
        tenant_ids.append(tenant_id)
        return tenant_id

    yield add

    with engine.begin() as connection:
        connection.execute(delete(Tenant).where(Tenant.id.in_(tenant_ids)))


def test_missing_key_gets_401(client):
    response = client.get("/whoami")

    assert response.status_code == 401
    assert response.json() == {"detail": "API key missing"}


def test_unknown_key_gets_401(client, add_tenant):
    add_tenant("Asha", generate_api_key())

    response = client.get("/whoami", headers={"X-API-Key": generate_api_key()})

    assert response.status_code == 401
    assert response.json() == {"detail": "API key not recognised"}


def test_each_key_finds_its_own_tenant(client, add_tenant):
    asha_key, ravi_key = generate_api_key(), generate_api_key()
    asha_id = add_tenant("Asha", asha_key)
    ravi_id = add_tenant("Ravi", ravi_key)

    asha = client.get("/whoami", headers={"X-API-Key": asha_key})
    ravi = client.get("/whoami", headers={"X-API-Key": ravi_key})

    assert (asha.status_code, asha.json()) == (200, {"tenant_id": asha_id})
    assert (ravi.status_code, ravi.json()) == (200, {"tenant_id": ravi_id})


def test_stolen_hash_does_not_work_as_a_key(client, add_tenant):
    asha_key = generate_api_key()
    add_tenant("Asha", asha_key)
    stolen_hash = hash_api_key(asha_key)

    response = client.get("/whoami", headers={"X-API-Key": stolen_hash})

    assert response.status_code == 401
