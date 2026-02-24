"""FastAPI application entry point.

Creates the app instance and registers the lifespan handler which:
    1. Creates the storage directory on disk (if it doesn't exist).
    2. Runs CREATE TABLE IF NOT EXISTS for all ORM models.

Usage:
    uvicorn app.main:app --reload          # development
    uvicorn app.main:app --host 0.0.0.0    # production / Docker
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.db import Base, engine
from app.routes import router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup: ensure storage directory and database tables exist."""
    os.makedirs(settings.STORAGE_DIR, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Secure File Sharing API", version="1.0.0", lifespan=lifespan)
app.include_router(router)
