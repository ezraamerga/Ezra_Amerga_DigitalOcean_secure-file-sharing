"""API route handlers for the Secure File Sharing service.

Endpoints (all prefixed with /api/v1):
    GET    /health                                 — Liveness probe
    POST   /files/upload                           — Upload a file (multipart form)
    GET    /files/download/{file_id}               — Download via signed URL
    POST   /files/{file_id}/sign                   — Generate a signed download URL
    DELETE /files/{file_id}                        — Delete a file (owner only)
    GET    /users/{user_id}/files                  — List a user's files (paginated)
    GET    /users/{user_id}/files/{file_id}/audit  — View audit log (owner only)

Route ordering note:
    Static path segments (e.g. /files/upload, /files/download) are registered
    BEFORE parameterised segments (e.g. /files/{file_id}) to avoid FastAPI
    matching "upload" or "download" as a file_id.
"""

import logging
import os
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import File as FileModel, AuditLog
from app.schemas import FileOut, SignRequest, SignOut, AuditLogOut
from app.signing import generate_signed_url, verify_signature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")

MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB


# ── Health ─────────────────────────────────────────────────────

@router.get("/health")
def health_check():
    """Liveness probe for load balancers and orchestrators."""
    return {"status": "healthy"}


# ── Upload (static path before parameterised) ─────────────────

@router.post("/files/upload", status_code=201, response_model=FileOut)
async def upload_file(
    user_id: str = Form(..., min_length=1),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Accept a file upload and store it in a non-public directory."""
    content = await file.read()

    if len(content) == 0:
        raise HTTPException(status_code=422, detail="File is empty")

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 100MB")

    file_id = str(uuid.uuid4())

    # Sanitize extension: only allow alphanumeric (e.g. .txt, .pdf)
    ext = os.path.splitext(file.filename or "")[1]
    if ext and not ext[1:].isalnum():
        ext = ""

    storage_path = os.path.join(settings.STORAGE_DIR, f"{file_id}{ext}")

    try:
        with open(storage_path, "wb") as f:
            f.write(content)
    except OSError:
        logger.exception("Failed to write file to disk: %s", storage_path)
        raise HTTPException(status_code=500, detail="Failed to store file")

    db_file = FileModel(
        id=file_id,
        user_id=user_id,
        original_filename=file.filename or "unnamed",
        file_size=len(content),
        content_type=file.content_type,
        storage_path=storage_path,
    )
    db.add(db_file)
    db.commit()
    db.refresh(db_file)

    logger.info("File %s uploaded by user %s (%d bytes)", file_id, user_id, len(content))
    return db_file


# ── Download (static prefix "download" before parameterised) ──

@router.get("/files/download/{file_id}")
def download_file(
    file_id: str,
    expires: int = Query(...),
    signature: str = Query(...),
    db: Session = Depends(get_db),
):
    """Serve a file if the signed URL is valid and not expired."""
    # Verify signature BEFORE checking file existence to avoid
    # leaking information about which file IDs exist.
    if not verify_signature(file_id, expires, signature, settings.SECRET_KEY):
        raise HTTPException(status_code=403, detail="Invalid or expired signature")

    db_file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if not os.path.exists(db_file.storage_path):
        raise HTTPException(status_code=404, detail="File not found on disk")

    logger.info("File %s downloaded via signed URL", file_id)
    return FileResponse(
        path=db_file.storage_path,
        filename=db_file.original_filename,
        media_type=db_file.content_type or "application/octet-stream",
    )


# ── Sign (parameterised) ──────────────────────────────────────

@router.post("/files/{file_id}/sign", response_model=SignOut)
def sign_file(
    file_id: str,
    body: SignRequest,
    db: Session = Depends(get_db),
):
    """Generate a time-limited signed download URL. Only the file owner can sign."""
    db_file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if db_file.user_id != body.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    url, expires_at = generate_signed_url(
        settings.BASE_URL, file_id, body.ttl, settings.SECRET_KEY
    )

    audit = AuditLog(
        file_id=file_id,
        user_id=body.user_id,
        ttl=body.ttl,
    )
    db.add(audit)
    db.commit()

    logger.info("Signed URL generated for file %s by user %s (ttl=%ds)", file_id, body.user_id, body.ttl)
    return SignOut(download_url=url, expires_at=expires_at)


# ── Delete ─────────────────────────────────────────────────────

@router.delete("/files/{file_id}", status_code=204)
def delete_file(
    file_id: str,
    user_id: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    """Delete a file and its audit history. Only the file owner can delete."""
    db_file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if db_file.user_id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    if os.path.exists(db_file.storage_path):
        os.remove(db_file.storage_path)

    db.query(AuditLog).filter(AuditLog.file_id == file_id).delete()
    db.delete(db_file)
    db.commit()

    logger.info("File %s deleted by user %s", file_id, user_id)


# ── User files ─────────────────────────────────────────────────

@router.get("/users/{user_id}/files", response_model=List[FileOut])
def list_user_files(
    user_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """List all files belonging to a user, sorted newest-first."""
    files = (
        db.query(FileModel)
        .filter(FileModel.user_id == user_id)
        .order_by(FileModel.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return files


# ── Audit log ──────────────────────────────────────────────────

@router.get(
    "/users/{user_id}/files/{file_id}/audit", response_model=List[AuditLogOut]
)
def get_audit_log(
    user_id: str,
    file_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """Return every signed-link generation event for a file. Owner only."""
    db_file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if db_file.user_id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    logs = (
        db.query(AuditLog)
        .filter(AuditLog.file_id == file_id)
        .order_by(AuditLog.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return logs
