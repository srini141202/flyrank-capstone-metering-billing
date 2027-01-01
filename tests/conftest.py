"""Shared test setup. Database tests use their own database, never the real one."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, text

# A new random name for every run, so it never belongs to an existing database.
TEST_DATABASE = f"metering_test_{uuid4().hex}"

# An environment variable wins over .env, so every Settings() created during
# the tests points at the test database.
os.environ["POSTGRES_DB"] = TEST_DATABASE

from app.config import Settings  # noqa: E402
from app.data.database import make_engine  # noqa: E402
from app.data.models import Subscription, Tenant, UsageEvent  # noqa: E402
from app.data.queries import find_tenant_id  # noqa: E402
from app.logic.api_keys import hash_api_key  # noqa: E402
from app.main import create_app  # noqa: E402
from scripts.seed import create_customer  # noqa: E402

PROJECT_ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
def engine():
    """Build a new test database with the real migrations, then delete it."""
    # CREATE and DROP DATABASE must be sent from another database, outside a
    # transaction.
    admin_engine = make_engine(Settings(postgres_db="postgres")).execution_options(
        isolation_level="AUTOCOMMIT"
    )

    # Safety guard: this fails if the database already exists. The DROP below can
    # only be reached after it succeeds, so it only deletes what this run created.
    with admin_engine.connect() as admin:
        admin.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))

    engine = make_engine(Settings())
    try:
        command.upgrade(Config(PROJECT_ROOT / "alembic.ini"), "head")
        yield engine
    finally:
        engine.dispose()
        with admin_engine.connect() as admin:
            # FORCE closes any connection that a failed test left open.
            admin.execute(text(f"DROP DATABASE {TEST_DATABASE} WITH (FORCE)"))
        admin_engine.dispose()


@pytest.fixture
def connection(engine):
    """Undo everything a test saved, so that tests cannot affect each other."""
    with engine.connect() as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine))


@pytest.fixture
def add_customer(engine):
    """Save customers for one test, then delete them and their usage.

    They must really be saved, because the app uses its own connection.
    """
    tenant_ids = []

    def add(name, plan_name):
        with engine.begin() as connection:
            api_key = create_customer(connection, name, plan_name)
            tenant_id = find_tenant_id(connection, hash_api_key(api_key))
        tenant_ids.append(tenant_id)
        return tenant_id, {"X-API-Key": api_key}

    yield add

    with engine.begin() as connection:
        for table in (UsageEvent, Subscription):
            connection.execute(delete(table).where(table.tenant_id.in_(tenant_ids)))
        connection.execute(delete(Tenant).where(Tenant.id.in_(tenant_ids)))
