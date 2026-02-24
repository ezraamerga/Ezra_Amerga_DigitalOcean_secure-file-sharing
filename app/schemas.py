from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# ── Input schemas ──────────────────────────────────────────────

class SignRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    ttl: int = Field(default=600, ge=1, le=86400)


# ── Output schemas ─────────────────────────────────────────────

class FileOut(BaseModel):
    id: str
    user_id: str
    original_filename: str
    file_size: int
    content_type: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class SignOut(BaseModel):
    download_url: str
    expires_at: datetime


class AuditLogOut(BaseModel):
    id: str
    file_id: str
    user_id: str
    ttl: int
    created_at: datetime

    model_config = {"from_attributes": True}
