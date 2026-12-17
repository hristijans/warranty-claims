"""Shared test helpers for the chat."""

import base64
import hashlib
import hmac
import json
import time

SECRET = "s3cret"


def mint(secret: str = SECRET, **over: object) -> str:
    payload = {"v": 1, "uid": 5, "cid": 7, "iid": 9, "exp": int(time.time()) + 60, **over}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    mac = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode()}"
