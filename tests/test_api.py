"""End-to-end API tests for the Secure File Sharing service.

26 tests covering every endpoint: happy paths, error cases, and edge cases.

Test setup:
    - Uses SQLite in-memory database (no external DB needed to run tests).
    - StaticPool ensures all connections share the same in-memory database.
    - Each test gets a fresh database (create_all / drop_all in autouse fixture).
    - File storage uses a temporary directory (tmp_path) for complete isolation.
    - Environment variables are set BEFORE importing app modules to override config.

Run with:
    pytest tests/ -v
"""

import os
import tempfile
import time

# Configure test environment BEFORE importing app modules so that
# config.py picks up these values instead of the production defaults.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp()
os.environ["BASE_URL"] = "http://testserver"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
import pytest  # noqa: E402

from app.main import app  # noqa: E402
from app.db import Base, get_db  # noqa: E402

# ── Test database setup ────────────────────────────────────────

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def setup(tmp_path):
    Base.metadata.create_all(bind=engine)
    from app import config
    config.settings.STORAGE_DIR = str(tmp_path)
    yield
    Base.metadata.drop_all(bind=engine)


# ── Helpers ────────────────────────────────────────────────────

def upload_file(user_id="user1", filename="test.txt", content=b"hello world"):
    return client.post(
        "/api/v1/files/upload",
        data={"user_id": user_id},
        files={"file": (filename, content, "text/plain")},
    )


def sign_file(file_id, user_id="user1", ttl=600):
    return client.post(
        f"/api/v1/files/{file_id}/sign",
        json={"user_id": user_id, "ttl": ttl},
    )


# ── Health ─────────────────────────────────────────────────────

def test_health():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


# ── Upload tests ───────────────────────────────────────────────

def test_upload_file():
    resp = upload_file()
    assert resp.status_code == 201
    data = resp.json()
    assert data["user_id"] == "user1"
    assert data["original_filename"] == "test.txt"
    assert data["file_size"] == 11
    assert "id" in data
    assert "created_at" in data


def test_upload_no_user_id():
    resp = client.post(
        "/api/v1/files/upload",
        files={"file": ("test.txt", b"data", "text/plain")},
    )
    assert resp.status_code == 422


def test_upload_no_file():
    resp = client.post(
        "/api/v1/files/upload",
        data={"user_id": "user1"},
    )
    assert resp.status_code == 422


def test_upload_empty_file():
    resp = client.post(
        "/api/v1/files/upload",
        data={"user_id": "user1"},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert resp.status_code == 422
    assert "empty" in resp.json()["detail"].lower()


def test_upload_empty_user_id():
    resp = client.post(
        "/api/v1/files/upload",
        data={"user_id": ""},
        files={"file": ("test.txt", b"data", "text/plain")},
    )
    assert resp.status_code == 422


def test_sign_empty_user_id():
    file_id = upload_file().json()["id"]
    resp = client.post(
        f"/api/v1/files/{file_id}/sign",
        json={"user_id": "", "ttl": 60},
    )
    assert resp.status_code == 422


# ── Sign tests ─────────────────────────────────────────────────

def test_sign_file():
    file_id = upload_file().json()["id"]
    resp = sign_file(file_id)
    assert resp.status_code == 200
    data = resp.json()
    assert "download_url" in data
    assert "expires_at" in data
    assert file_id in data["download_url"]


def test_sign_nonexistent_file():
    resp = sign_file("nonexistent-id")
    assert resp.status_code == 404


def test_sign_wrong_user():
    file_id = upload_file(user_id="owner").json()["id"]
    resp = sign_file(file_id, user_id="intruder")
    assert resp.status_code == 403


def test_sign_invalid_ttl():
    file_id = upload_file().json()["id"]
    resp = client.post(
        f"/api/v1/files/{file_id}/sign",
        json={"user_id": "user1", "ttl": 0},
    )
    assert resp.status_code == 422


def test_sign_ttl_too_large():
    file_id = upload_file().json()["id"]
    resp = client.post(
        f"/api/v1/files/{file_id}/sign",
        json={"user_id": "user1", "ttl": 100000},
    )
    assert resp.status_code == 422


# ── Download tests ─────────────────────────────────────────────

def test_download_file():
    file_id = upload_file(content=b"secret data").json()["id"]
    sign_resp = sign_file(file_id)
    url = sign_resp.json()["download_url"]
    # Extract path + query from full URL
    path = url.replace("http://testserver", "")

    resp = client.get(path)
    assert resp.status_code == 200
    assert resp.content == b"secret data"


def test_download_invalid_signature():
    file_id = upload_file().json()["id"]
    resp = client.get(
        f"/api/v1/files/download/{file_id}",
        params={"expires": int(time.time()) + 600, "signature": "bad-sig"},
    )
    assert resp.status_code == 403


def test_download_expired_link():
    file_id = upload_file().json()["id"]
    # Create a signature that's already expired
    from app.signing import generate_signature
    expired_ts = int(time.time()) - 10
    sig = generate_signature(file_id, expired_ts, "test-secret-key")

    resp = client.get(
        f"/api/v1/files/download/{file_id}",
        params={"expires": expired_ts, "signature": sig},
    )
    assert resp.status_code == 403


def test_download_missing_params():
    resp = client.get("/api/v1/files/download/some-id")
    assert resp.status_code == 422


def test_download_nonexistent_file():
    from app.signing import generate_signature
    fake_id = "nonexistent-id"
    expires = int(time.time()) + 600
    sig = generate_signature(fake_id, expires, "test-secret-key")

    resp = client.get(
        f"/api/v1/files/download/{fake_id}",
        params={"expires": expires, "signature": sig},
    )
    assert resp.status_code == 404


# ── List files tests ───────────────────────────────────────────

def test_list_user_files():
    upload_file(user_id="alice", filename="a.txt")
    upload_file(user_id="alice", filename="b.txt")
    upload_file(user_id="bob", filename="c.txt")

    resp = client.get("/api/v1/users/alice/files")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert all(f["user_id"] == "alice" for f in data)


def test_list_user_files_empty():
    resp = client.get("/api/v1/users/nobody/files")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_user_files_pagination():
    for i in range(5):
        upload_file(user_id="pager", filename=f"file{i}.txt")

    resp = client.get("/api/v1/users/pager/files", params={"limit": 2, "offset": 0})
    assert len(resp.json()) == 2

    resp = client.get("/api/v1/users/pager/files", params={"limit": 2, "offset": 4})
    assert len(resp.json()) == 1


# ── Audit log tests ───────────────────────────────────────────

def test_audit_log():
    file_id = upload_file().json()["id"]
    sign_file(file_id, ttl=300)
    sign_file(file_id, ttl=600)

    resp = client.get(f"/api/v1/users/user1/files/{file_id}/audit")
    assert resp.status_code == 200
    logs = resp.json()
    assert len(logs) == 2
    assert logs[0]["file_id"] == file_id
    assert logs[0]["user_id"] == "user1"


def test_audit_log_nonexistent_file():
    resp = client.get("/api/v1/users/user1/files/nonexistent/audit")
    assert resp.status_code == 404


def test_audit_log_wrong_user():
    file_id = upload_file(user_id="owner").json()["id"]
    resp = client.get(f"/api/v1/users/intruder/files/{file_id}/audit")
    assert resp.status_code == 403


# ── Delete tests ───────────────────────────────────────────────

def test_delete_file():
    file_id = upload_file().json()["id"]
    resp = client.delete(f"/api/v1/files/{file_id}", params={"user_id": "user1"})
    assert resp.status_code == 204

    # Verify file is gone
    resp = client.get("/api/v1/users/user1/files")
    assert len(resp.json()) == 0


def test_delete_nonexistent_file():
    resp = client.delete("/api/v1/files/fake-id", params={"user_id": "user1"})
    assert resp.status_code == 404


def test_delete_wrong_user():
    file_id = upload_file(user_id="owner").json()["id"]
    resp = client.delete(f"/api/v1/files/{file_id}", params={"user_id": "intruder"})
    assert resp.status_code == 403
