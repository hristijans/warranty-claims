"""File storage and short-lived signed download URLs for the AI service."""

import hashlib
from typing import Any

from django.core import signing
from django.core.files.base import ContentFile

PDF_MAGIC = b"%PDF-"
MAX_PDF_BYTES = 10 * 1024 * 1024
URL_MAX_AGE_SECONDS = 300
_SALT = "policies.attempt-file"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signed_file_path(attempt_id: int) -> str:
    token = signing.TimestampSigner(salt=_SALT).sign(str(attempt_id))
    return f"/api/internal/policy-files/{token}"


def attempt_id_from_token(token: str) -> int | None:
    try:
        value = signing.TimestampSigner(salt=_SALT).unsign(token, max_age=URL_MAX_AGE_SECONDS)
    except signing.BadSignature:
        return None
    return int(value) if value.isdigit() else None


def content_file(data: bytes, name: str) -> Any:
    return ContentFile(data, name=name)
