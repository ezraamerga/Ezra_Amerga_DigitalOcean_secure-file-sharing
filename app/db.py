"""SQLAlchemy database engine, session factory, and dependency provider.

get_db() is a FastAPI dependency that yields a database session and
guarantees it is closed after the request completes, even if an
exception is raised (via the try/finally pattern).
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from app.config import settings

engine = create_engine(settings.DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Yield a SQLAlchemy session, closing it when the request finishes."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
