# Secure File Sharing API

A REST API for uploading files, generating time-limited cryptographically signed download links, and tracking access through audit logs.

## Features

- **File Upload** — store files in a non-public directory, associated with a `user_id`
- **Signed URLs** — HMAC-SHA256 signed download links with configurable TTL (survives restarts)
- **Secure Download** — validates signature and expiry before serving the file
- **Audit Logging** — records every signed-link generation (who, which file, TTL)
- **File Metadata** — query files by owner with pagination

## Tech Stack

- Python 3.12, FastAPI, SQLAlchemy, PostgreSQL
- Docker & Docker Compose for deployment
- pytest for testing (SQLite in-memory)

## Quick Start

### Docker Compose (recommended)

```bash
docker-compose up --build
```

The API is available at `http://localhost:8000`. Health check: `GET /api/v1/health`.

### Local Development

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
# Set environment variables (see .env.example)
uvicorn app.main:app --reload
```

### Run Tests

```bash
pytest tests/ -v
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/health` | Health check |
| `POST` | `/api/v1/files/upload` | Upload a file (multipart: `user_id` + `file`) |
| `POST` | `/api/v1/files/{file_id}/sign` | Generate signed download URL |
| `GET` | `/api/v1/files/download/{file_id}` | Download via signed URL |
| `DELETE` | `/api/v1/files/{file_id}?user_id=` | Delete a file (owner only) |
| `GET` | `/api/v1/users/{user_id}/files` | List user's files (paginated) |
| `GET` | `/api/v1/users/{user_id}/files/{file_id}/audit` | View audit log for a file |

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `postgresql://postgres:postgres@db:5432/fileshare` | Database connection string |
| `SECRET_KEY` | `change-me-in-production` | HMAC signing key (must be stable across restarts) |
| `STORAGE_DIR` | `./storage` | Non-public directory for file storage |
| `BASE_URL` | `http://localhost:8000` | Base URL for generating download links |

## Local Validation

With the server running (`docker-compose up --build` or `uvicorn app.main:app`), run this script to validate all endpoints:

```bash
# 1. Health check
curl -s http://localhost:8000/api/v1/health | python3 -m json.tool
# Expected: {"status": "healthy"}

# 2. Upload a file
UPLOAD=$(curl -s -X POST http://localhost:8000/api/v1/files/upload \
  -F "user_id=alice" -F "file=@README.md")
echo "$UPLOAD" | python3 -m json.tool
# Expected: 201 with id, user_id, original_filename, file_size, created_at

# 3. Extract file ID
FILE_ID=$(echo "$UPLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")

# 4. Generate signed download URL (TTL = 120 seconds)
SIGN=$(curl -s -X POST "http://localhost:8000/api/v1/files/$FILE_ID/sign" \
  -H "Content-Type: application/json" -d '{"user_id":"alice","ttl":120}')
echo "$SIGN" | python3 -m json.tool
# Expected: download_url with signature + expires_at

# 5. Download via signed URL
DOWNLOAD_URL=$(echo "$SIGN" | python3 -c "import sys,json; print(json.load(sys.stdin)['download_url'])")
curl -s "$DOWNLOAD_URL" | head -c 200
# Expected: file content

# 6. Wrong user tries to sign → 403
curl -s -X POST "http://localhost:8000/api/v1/files/$FILE_ID/sign" \
  -H "Content-Type: application/json" -d '{"user_id":"bob","ttl":60}' | python3 -m json.tool
# Expected: {"detail": "Access denied"}

# 7. Invalid signature → 403
curl -s "http://localhost:8000/api/v1/files/download/$FILE_ID?expires=9999999999&signature=fake" | python3 -m json.tool
# Expected: {"detail": "Invalid or expired signature"}

# 8. List user files
curl -s http://localhost:8000/api/v1/users/alice/files | python3 -m json.tool
# Expected: array of file objects

# 9. View audit log
curl -s "http://localhost:8000/api/v1/users/alice/files/$FILE_ID/audit" | python3 -m json.tool
# Expected: array of audit entries with file_id, user_id, ttl, created_at

# 10. Delete file → 204
curl -s -X DELETE "http://localhost:8000/api/v1/files/$FILE_ID?user_id=alice" -w "\nHTTP Status: %{http_code}\n"
# Expected: HTTP Status: 204
```

You can also open **http://localhost:8000/docs** for the interactive Swagger UI.

## How Signing Works

1. Owner calls `POST /api/v1/files/{file_id}/sign` with `user_id` and `ttl` (seconds)
2. Server computes `HMAC-SHA256(SECRET_KEY, "{file_id}:{expires_timestamp}")`
3. Returns a URL: `/api/v1/files/download/{file_id}?expires=<ts>&signature=<hex>`
4. Download endpoint verifies the signature and checks expiry before serving the file
5. The `SECRET_KEY` lives in an environment variable, so signed URLs survive service restarts
