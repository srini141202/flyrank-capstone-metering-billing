"""Creates the connection to PostgreSQL."""

from sqlalchemy import Engine, create_engine

from app.config import CONNECTION_SETTINGS, Settings


def make_engine(settings: Settings) -> Engine:
    # The engine opens connections only when they are first needed.
    return create_engine(settings.database_url, connect_args=CONNECTION_SETTINGS)
