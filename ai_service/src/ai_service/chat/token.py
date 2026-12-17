"""Verify the chat stream token Django minted. The service keeps no user store: the token is it."""

import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass


class TokenInvalid(Exception):
    """Not a token this service can trust."""


class TokenExpired(Exception):
    """A genuine token whose time is up."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    claim_id: int
    inspection_id: int
    expires_at: int


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify(secret: str, token: str, *, now: float | None = None) -> TokenClaims:
    if not secret:
        raise TokenInvalid("no secret configured")
    body, _, signature = token.partition(".")
    if not body or not signature:
        raise TokenInvalid("malformed")
    try:
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            raise TokenInvalid("bad signature")
        payload = json.loads(_unb64(body))
        if payload["v"] != 1:
            raise TokenInvalid("unknown version")
        claims = TokenClaims(
            user_id=int(payload["uid"]),
            claim_id=int(payload["cid"]),
            inspection_id=int(payload["iid"]),
            expires_at=int(payload["exp"]),
        )
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise TokenInvalid("malformed") from exc
    if (time.time() if now is None else now) >= claims.expires_at:
        raise TokenExpired
    return claims
