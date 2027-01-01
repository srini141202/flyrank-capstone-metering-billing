"""Builds the application. Run it with: uvicorn app.main:app"""

from fastapi import FastAPI
from sqlalchemy import Engine

from app.api.routes import router
from app.config import Settings
from app.data.database import make_engine


def create_app(engine: Engine) -> FastAPI:
    app = FastAPI(title="Usage Metering & Billing Engine")
    app.state.engine = engine
    app.include_router(router)
    return app


app = create_app(make_engine(Settings()))
