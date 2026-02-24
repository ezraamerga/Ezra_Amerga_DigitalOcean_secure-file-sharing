"""Pydantic schemas for request validation and response serialization.

Input schemas (what the client sends):
    SignRequest — user_id + ttl with validation bounds.

Output schemas (what the API returns):
    FileOut     — File metadata (excludes internal storage_path).
    SignOut      — Signed download URL with expiry timestamp.
    AuditLogOut — Record of a signed-URL generation event.

Keeping input and output schemas separate prevents accidentally exposing
internal fields (like storage_path) in API responses.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# ── Input schemas ──────────────────────────────────────────────

class SignRequest(BaseModel):
    """Request body for generating a signed download URL."""

    user_id: str = Field(..., min_length=1, description="Owner of the file")
    ttl: int = Field(
        default=600, ge=1, le=86400,
        description="Time-to-live in seconds (min 1, max 86400)"
    )


# ── Output schemas ─────────────────────────────────────────────

class FileOut(BaseModel):
    """Public file metadata returned after upload or when listing files."""

    id: str
    user_id: str
    original_filename: str
    file_size: int
    content_type: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class SignOut(BaseModel):
    """Response containing the signed download URL and its expiry."""

    download_url: str
    expires_at: datetime


class AuditLogOut(BaseModel):
    """A single audit log entry for a signed-URL generation event."""

    id: str
    file_id: str
    user_id: str
    ttl: int
    created_at: datetime

    model_config = {"from_attributes": True}
