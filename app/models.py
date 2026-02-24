"""SQLAlchemy ORM models for file metadata and audit logging.

Tables:
    files      — One row per uploaded file (metadata only; bytes live on disk).
    audit_logs — One row per signed-URL generation event. Foreign-keyed to files.

Design notes:
    - Primary keys are UUIDs (generated in Python) to avoid sequential ID guessing.
    - user_id and file_id are indexed for fast filtered queries.
    - storage_path is an internal field and is never exposed through the API.
    - All timestamps are timezone-aware (UTC).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, BigInteger, Integer, DateTime, ForeignKey

from app.db import Base


class File(Base):
    """Metadata for an uploaded file. The actual bytes live on disk at storage_path."""

    __tablename__ = "files"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    original_filename = Column(String, nullable=False)
    file_size = Column(BigInteger, nullable=False)
    content_type = Column(String, nullable=True)
    storage_path = Column(String, nullable=False)  # Internal — never returned to client
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class AuditLog(Base):
    """Records every signed-URL generation event for traceability."""

    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    file_id = Column(String, ForeignKey("files.id"), nullable=False, index=True)
    user_id = Column(String, nullable=False, index=True)
    ttl = Column(Integer, nullable=False)
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
