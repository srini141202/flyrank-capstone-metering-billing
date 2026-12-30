"""Tells Alembic how to connect and which models to compare with."""

from alembic import context

from app.config import Settings
from app.data.database import make_engine
from app.data.models import Base

if context.is_offline_mode():
    # "alembic upgrade head --sql" only prints the SQL. It never connects.
    context.configure(
        dialect_name="postgresql",
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = make_engine(Settings())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        # One transaction: if any step fails, PostgreSQL undoes all of it.
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
