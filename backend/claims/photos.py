"""Photo checks and the stripped copy we store."""

import io
import uuid
from dataclasses import dataclass

from django.core import signing
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
URL_MAX_AGE_SECONDS = 300
_SALT = "claims.photo"
_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "MPO": ("image/jpeg", "jpg"),  # multi-picture JPEG from some phones
    "PNG": ("image/png", "png"),
}


@dataclass(frozen=True)
class CleanPhoto:
    data: bytes
    content_type: str
    name: str  # server-generated storage name


class NotAnImage(ValueError):
    pass


def clean(raw: bytes) -> CleanPhoto:
    """Decode the image and re-encode it, which drops EXIF (GPS included) and other metadata."""
    if not raw:
        raise NotAnImage("The file is empty.")
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            fmt = probe.format or ""
            if fmt not in _FORMATS:
                raise NotAnImage("File type not accepted (JPG or PNG).")
            width, height = probe.size
            if width * height > MAX_PIXELS:
                raise NotAnImage("Image is too large.")
            probe.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            upright = ImageOps.exif_transpose(image) or image
            out = io.BytesIO()
            if fmt in ("JPEG", "MPO"):
                upright.convert("RGB").save(out, "JPEG", quality=90)
            else:
                upright.save(out, "PNG")
    except NotAnImage:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise NotAnImage("File is not a valid JPG or PNG image.") from None
    content_type, extension = _FORMATS[fmt]
    return CleanPhoto(out.getvalue(), content_type, f"{uuid.uuid4().hex}.{extension}")


def signed_token(photo_id: int) -> str:
    token: str = signing.TimestampSigner(salt=_SALT).sign(str(photo_id))
    return token


def photo_id_from_token(token: str) -> int | None:
    try:
        value: str = signing.TimestampSigner(salt=_SALT).unsign(token, max_age=URL_MAX_AGE_SECONDS)
    except signing.BadSignature:
        return None
    return int(value) if value.isdigit() else None
