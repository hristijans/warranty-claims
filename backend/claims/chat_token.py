"""The chat stream token: signed here, verified by the AI service with the same secret.

Format: base64url(JSON payload) "." base64url(HMAC-SHA256). The AI service keeps no user store;
the token names the user, claim and inspection it is good for, and when it stops.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Any

VERSION = 1


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def sign(
    secret: str, *, user_id: int, claim_id: int, inspection_id: int, ttl: int
) -> tuple[str, int]:
    expires = int(time.time()) + ttl
    payload: dict[str, Any] = {
        "v": VERSION,
        "uid": user_id,
        "cid": claim_id,
        "iid": inspection_id,
        "exp": expires,
    }
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    mac = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(mac)}", expires
