# Secure File Sharing API

A REST API for securely uploading files, generating time-limited cryptographically signed download URLs, and tracking access through audit logs. Signed URLs are **stateless** and survive service restarts.

---

## Table of Contents

- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [API Endpoints](#api-endpoints)
- [Request & Response Examples](#request--response-examples)
- [How Signing Works](#how-signing-works)
- [Security Measures](#security-measures)
- [Testing](#testing)
- [Environment Variables](#environment-variables)
- [Deployment](#deployment)

---

## Architecture

```
Client (curl / browser)
        |
   Upload / Sign / List ───── Download file
   (auth by user_id)          (auth by HMAC signature)
        |                           |
        v                           v
┌──────────────────────────────────────────────┐
│              FastAPI Application              │
│                                              │
│  routes.py ─── schemas.py ─── signing.py     │
│  (endpoints)   (validation)   (HMAC crypto)  │
│      |                                       │
│   db.py ──── config.py                       │
│  (sessions)  (env vars)                      │
└──────────┬───────────────────────────────────┘
           |
     ┌─────┴──────┐        ┌──────────────┐
     │ PostgreSQL  │        │  Local Disk   │
     │ (metadata)  │        │  ./storage/   │
     │             │        │  (file bytes) │
     │ - files     │        │              │
     │ - audit_logs│        │  abc-123.txt │
     └────────────┘        └──────────────┘
```

**Key point:** File metadata (owner, filename, size) lives in PostgreSQL. The actual bytes are stored on disk using UUID filenames to prevent path traversal. The two are linked by `file_id`.

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Framework | Python 3.12, FastAPI |
| ORM | SQLAlchemy 2.0 |
| Database | PostgreSQL 16 (prod), SQLite in-memory (tests) |
| Crypto | HMAC-SHA256 (`hmac` stdlib) |
| Validation | Pydantic v2 with `pydantic-settings` |
| Containerization | Docker, Docker Compose |
| CI | GitHub Actions |
| Testing | pytest, httpx (26 tests) |

---

## Project Structure

```
app/
├── config.py      # Reads DATABASE_URL, SECRET_KEY, etc. from env vars
│                  # Fixes postgres:// → postgresql:// for DigitalOcean
├── db.py          # SQLAlchemy engine + session factory
│                  # get_db() dependency: yield session, close in finally
├── models.py      # 2 tables: files + audit_logs
│                  # Indexes on user_id, file_id for query performance
├── schemas.py     # Separate input vs output Pydantic models
│                  # Input: SignRequest (validates user_id + ttl bounds)
│                  # Output: FileOut, SignOut, AuditLogOut
├── signing.py     # Pure functions — no DB, no side effects
│                  # HMAC-SHA256 sign, verify, URL generation
├── routes.py      # All 7 endpoints with logging and error handling
│                  # Static paths registered before parameterized paths
└── main.py        # App creation + lifespan (table creation + storage dir)

tests/
└── test_api.py    # 26 tests: happy paths, error cases, edge cases
```

---

## Getting Started

### Prerequisites

- Python 3.9+ (3.12 recommended)
- PostgreSQL (or use Docker Compose)

### Option 1: Docker Compose (recommended)

```bash
git clone https://github.com/ezraamerga/Ezra_Amerga_DigitalOcean_secure-file-sharing.git
cd Ezra_Amerga_DigitalOcean_secure-file-sharing

docker-compose up --build
```

The API is available at `http://localhost:8000`. Swagger docs at `http://localhost:8000/docs`.

### Option 2: Local Development

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# Copy and edit environment variables
cp .env.example .env

# Start the server
uvicorn app.main:app --reload
```

### Run Tests

```bash
pytest tests/ -v
```

Tests use an in-memory SQLite database — no external database needed.

---

## API Endpoints

All endpoints are prefixed with `/api/v1`.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/health` | None | Health check |
| `POST` | `/files/upload` | `user_id` (form) | Upload a file |
| `POST` | `/files/{file_id}/sign` | `user_id` (body) | Generate a signed download URL |
| `GET` | `/files/download/{file_id}` | HMAC signature | Download a file via signed URL |
| `DELETE` | `/files/{file_id}?user_id=` | `user_id` (query) | Delete a file (owner only) |
| `GET` | `/users/{user_id}/files` | Path param | List user's files (paginated) |
| `GET` | `/users/{user_id}/files/{file_id}/audit` | Path param | View audit log for a file |

---

## Request & Response Examples

### 1. Health Check

```bash
curl http://localhost:8000/api/v1/health
```

```json
{ "status": "healthy" }
```

### 2. Upload a File

```bash
curl -X POST http://localhost:8000/api/v1/files/upload \
  -F "user_id=alice" \
  -F "file=@document.pdf"
```

**Response (201 Created):**

```json
{
  "id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "user_id": "alice",
  "original_filename": "document.pdf",
  "file_size": 24576,
  "content_type": "application/pdf",
  "created_at": "2025-01-15T10:30:00Z"
}
```

### 3. Generate a Signed Download URL

```bash
curl -X POST http://localhost:8000/api/v1/files/a1b2c3d4-e5f6-7890-abcd-ef1234567890/sign \
  -H "Content-Type: application/json" \
  -d '{"user_id": "alice", "ttl": 120}'
```

**Response (200 OK):**

```json
{
  "download_url": "http://localhost:8000/api/v1/files/download/a1b2c3d4-...?expires=1705312400&signature=8f3a...",
  "expires_at": "2025-01-15T10:32:00Z"
}
```

The `ttl` field is in seconds (min: 1, max: 86400). Default is 600 seconds (10 minutes).

### 4. Download via Signed URL

```bash
curl "http://localhost:8000/api/v1/files/download/a1b2c3d4-...?expires=1705312400&signature=8f3a..."
```

**Response:** The raw file bytes with appropriate `Content-Type` and `Content-Disposition` headers.

**Error — expired or invalid signature (403):**

```json
{ "detail": "Invalid or expired signature" }
```

### 5. List User's Files

```bash
curl "http://localhost:8000/api/v1/users/alice/files?limit=10&offset=0"
```

**Response (200 OK):**

```json
[
  {
    "id": "a1b2c3d4-...",
    "user_id": "alice",
    "original_filename": "document.pdf",
    "file_size": 24576,
    "content_type": "application/pdf",
    "created_at": "2025-01-15T10:30:00Z"
  }
]
```

Pagination: `limit` (1–100, default 20), `offset` (default 0). Results sorted newest-first.

### 6. View Audit Log

```bash
curl "http://localhost:8000/api/v1/users/alice/files/a1b2c3d4-.../audit"
```

**Response (200 OK):**

```json
[
  {
    "id": "f7e8d9c0-...",
    "file_id": "a1b2c3d4-...",
    "user_id": "alice",
    "ttl": 120,
    "created_at": "2025-01-15T10:30:05Z"
  }
]
```

### 7. Delete a File

```bash
curl -X DELETE "http://localhost:8000/api/v1/files/a1b2c3d4-...?user_id=alice"
```

**Response:** `204 No Content` (empty body).

### Error Responses

| Status | Meaning | Example |
|--------|---------|---------|
| `403` | Forbidden — wrong owner or bad signature | `{"detail": "Access denied"}` |
| `404` | Not found — file doesn't exist | `{"detail": "File not found"}` |
| `413` | Payload too large — file exceeds 100MB | `{"detail": "File too large. Maximum size is 100MB"}` |
| `422` | Validation error — missing or invalid fields | `{"detail": "File is empty"}` |

---

## How Signing Works

```
1. Owner requests:  POST /files/{file_id}/sign  { user_id, ttl: 120 }

2. Server computes:
   expires    = current_time + ttl
   message    = "{file_id}:{expires}"
   signature  = HMAC-SHA256(SECRET_KEY, message)

3. Server returns:
   download_url = /files/download/{file_id}?expires={ts}&signature={hex}

4. Anyone with the URL:  GET /files/download/{file_id}?expires=X&signature=Y

5. Server verifies:
   a) Is it expired?  → time.time() > expires  → 403
   b) Does HMAC match? → hmac.compare_digest(expected, signature) → 403
   c) File exists?    → db lookup  → 404
   d) All good        → stream file bytes → 200
```

### Why It Survives Restarts

The signature depends **only** on:
- `file_id` — embedded in the URL
- `expires` — embedded in the URL
- `SECRET_KEY` — stored as an environment variable

No server-side state. No token database. No session store. As long as the `SECRET_KEY` environment variable doesn't change, every previously-issued URL remains valid until it expires.

---

## Security Measures

| # | Measure | Purpose |
|---|---------|---------|
| 1 | **HMAC-SHA256** | Cryptographically secure signatures — infeasible to forge without `SECRET_KEY` |
| 2 | **`hmac.compare_digest()`** | Constant-time comparison prevents timing attacks |
| 3 | **Signature verified before file lookup** | Prevents attackers from probing valid file IDs (no information leakage) |
| 4 | **UUID filenames on disk** | Prevents path traversal attacks — original name stored in DB only |
| 5 | **Extension sanitization** | Only alphanumeric extensions allowed (blocks `../../etc/passwd`) |
| 6 | **`min_length=1` on `user_id`** | Prevents empty-string bypass on ownership checks |
| 7 | **100MB file size limit** | Prevents disk exhaustion |
| 8 | **Non-public storage directory** | Files not served by a static file handler |
| 9 | **`SECRET_KEY` from environment** | Not hardcoded, not in source control |
| 10 | **TTL bounded (1–86400s)** | Prevents infinite or zero-second links |

---

## Testing

26 tests covering every endpoint:

```
tests/test_api.py
├── test_health                     # GET /health → 200
├── Upload (5 tests)
│   ├── test_upload_file            # Happy path → 201
│   ├── test_upload_no_user_id      # Missing user_id → 422
│   ├── test_upload_no_file         # Missing file → 422
│   ├── test_upload_empty_file      # Zero-byte file → 422
│   └── test_upload_empty_user_id   # Empty string user_id → 422
├── Sign (6 tests)
│   ├── test_sign_file              # Happy path → 200
│   ├── test_sign_nonexistent       # Bad file_id → 404
│   ├── test_sign_wrong_user        # Not the owner → 403
│   ├── test_sign_invalid_ttl       # ttl < 1 → 422
│   ├── test_sign_ttl_too_large     # ttl > 86400 → 422
│   └── test_sign_empty_user_id     # Empty string → 422
├── Download (5 tests)
│   ├── test_download_signed        # Happy path → 200
│   ├── test_download_invalid_sig   # Forged signature → 403
│   ├── test_download_expired       # Expired link → 403
│   ├── test_download_missing_params # No query params → 422
│   └── test_download_nonexistent   # Valid sig, no file → 404
├── List (3 tests)
│   ├── test_list_user_files        # Returns user's files
│   ├── test_list_empty             # No files → empty array
│   └── test_list_pagination        # limit/offset works
├── Audit (3 tests)
│   ├── test_audit_log              # Returns sign events
│   ├── test_audit_nonexistent      # Bad file_id → 404
│   └── test_audit_wrong_user       # Not the owner → 403
└── Delete (3 tests)
    ├── test_delete_file            # Owner deletes → 204
    ├── test_delete_nonexistent     # Bad file_id → 404
    └── test_delete_wrong_user      # Not the owner → 403
```

**Test isolation:** Each test gets a fresh in-memory SQLite database (`create_all` + `drop_all`) and a temporary storage directory. Tests cannot affect each other.

**`StaticPool` for SQLite:** In-memory SQLite databases are per-connection. `StaticPool` forces all connections to share one database, so tables created in the fixture are visible during the test.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `postgresql://postgres:postgres@db:5432/fileshare` | PostgreSQL connection string |
| `SECRET_KEY` | `change-me-in-production` | HMAC signing key — **must be stable** across restarts |
| `STORAGE_DIR` | `./storage` | Non-public directory for file bytes |
| `BASE_URL` | `http://localhost:8000` | Base URL for signed download links |

Copy `.env.example` to `.env` for local development:

```bash
cp .env.example .env
```

---

## Deployment

### Docker

```bash
docker-compose up --build
```

This starts PostgreSQL 16 and the FastAPI app. The database uses a named volume (`pgdata`) for persistence. File storage uses a separate volume (`file_storage`).

### DigitalOcean App Platform

1. Connect your GitHub repository
2. App Platform auto-detects the `Dockerfile`
3. Add a **Dev Database** (PostgreSQL) — the `DATABASE_URL` is injected automatically
4. Set these environment variables:
   - `SECRET_KEY` — a strong random string
   - `STORAGE_DIR` — `/storage`
   - `BASE_URL` — your app URL (e.g., `https://your-app.ondigitalocean.app`)
5. Scale containers to 1 instance

### CI Pipeline

GitHub Actions runs on every push and pull request to `main`:

```yaml
- Checkout code
- Setup Python 3.12
- Install dependencies
- Run pytest (26 tests)
```

---

## Local Validation Script

With the server running, this script validates every endpoint end-to-end:

```bash
# 1. Health check
curl -s http://localhost:8000/api/v1/health | python3 -m json.tool
# Expected: {"status": "healthy"}

# 2. Upload a file
UPLOAD=$(curl -s -X POST http://localhost:8000/api/v1/files/upload \
  -F "user_id=alice" -F "file=@README.md")
echo "$UPLOAD" | python3 -m json.tool

# 3. Extract file ID
FILE_ID=$(echo "$UPLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")

# 4. Generate signed download URL (TTL = 120 seconds)
SIGN=$(curl -s -X POST "http://localhost:8000/api/v1/files/$FILE_ID/sign" \
  -H "Content-Type: application/json" -d '{"user_id":"alice","ttl":120}')
echo "$SIGN" | python3 -m json.tool

# 5. Download via signed URL
DOWNLOAD_URL=$(echo "$SIGN" | python3 -c "import sys,json; print(json.load(sys.stdin)['download_url'])")
curl -s "$DOWNLOAD_URL" | head -c 200

# 6. Wrong user tries to sign → 403
curl -s -X POST "http://localhost:8000/api/v1/files/$FILE_ID/sign" \
  -H "Content-Type: application/json" -d '{"user_id":"bob","ttl":60}' | python3 -m json.tool

# 7. Invalid signature → 403
curl -s "http://localhost:8000/api/v1/files/download/$FILE_ID?expires=9999999999&signature=fake" | python3 -m json.tool

# 8. List user files
curl -s http://localhost:8000/api/v1/users/alice/files | python3 -m json.tool

# 9. View audit log
curl -s "http://localhost:8000/api/v1/users/alice/files/$FILE_ID/audit" | python3 -m json.tool

# 10. Delete file → 204
curl -s -X DELETE "http://localhost:8000/api/v1/files/$FILE_ID?user_id=alice" -w "\nHTTP Status: %{http_code}\n"
```

Interactive API docs are also available at **http://localhost:8000/docs** (Swagger UI).
