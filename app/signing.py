"""HMAC-SHA256 signing utilities for generating and verifying download URLs.

The secret key is read from an environment variable so that signed URLs
remain valid across service restarts.
"""

import hmac
import hashlib
import time
from datetime import datetime, timezone
from typing import Tuple


def generate_signature(file_id: str, expires: int, secret_key: str) -> str:
    """Create an HMAC-SHA256 hex digest for a file_id + expiry pair."""
    message = f"{file_id}:{expires}"
    return hmac.new(
        secret_key.encode(), message.encode(), hashlib.sha256
    ).hexdigest()


def generate_signed_url(
    base_url: str, file_id: str, ttl: int, secret_key: str
) -> Tuple[str, datetime]:
    """Build a complete signed download URL with an expiry timestamp."""
    expires = int(time.time()) + ttl
    signature = generate_signature(file_id, expires, secret_key)
    url = f"{base_url}/api/v1/files/download/{file_id}?expires={expires}&signature={signature}"
    expires_at = datetime.fromtimestamp(expires, tz=timezone.utc)
    return url, expires_at


def verify_signature(
    file_id: str, expires: int, signature: str, secret_key: str
) -> bool:
    """Verify that a signature is valid and the link has not expired.

    Uses hmac.compare_digest for constant-time comparison to prevent
    timing attacks.
    """
    if time.time() > expires:
        return False
    expected = generate_signature(file_id, expires, secret_key)
    return hmac.compare_digest(expected, signature)
