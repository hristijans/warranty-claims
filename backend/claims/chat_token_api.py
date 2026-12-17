"""Mint the short-lived token the browser presents to the AI service's chat stream."""

import datetime
from typing import Any, Literal

from django.conf import settings
from django.http import HttpRequest
from ninja import Router, Schema
from ninja.utils import check_csrf

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope
from commands.service import error_response

from . import chat_token
from .common import pk as _pk
from .models import ClaimStatus, Inspection, InspectionMode

router = Router()
_technician = require_role(ROLE_TECHNICIAN)


class TokenOut(Schema):
    token: str
    expires_at: str  # UTC ISO-8601


class TokenEnvelope(Schema):
    ok: Literal[True]
    result: TokenOut


@router.post(
    "/inspections/{inspection_id}/chat-token",
    response={200: TokenEnvelope, 403: ErrorEnvelope, 503: ErrorEnvelope},
    auth=_technician,
)
def mint_chat_token(request: HttpRequest, inspection_id: str) -> Any:
    # Not a command (it writes nothing), but a POST that issues a credential: CSRF-protected.
    if check_csrf(request) is not None:
        raise ForbiddenPrincipal
    if not settings.CHAT_TOKEN_SECRET:
        return error_response(CommandError(ErrorCode.TRANSIENT, "Chat is not available now."))
    pk = _pk(inspection_id)
    inspection = Inspection.objects.select_related("claim").filter(pk=pk).first() if pk else None
    if (
        inspection is None
        or inspection.deleted_at is not None
        or inspection.claim.deleted_at is not None
        or inspection.claim.owner_id != request.auth.pk
        or inspection.mode != InspectionMode.CHAT
        or inspection.claim.status != ClaimStatus.GATHERING_EVIDENCE
    ):
        raise ForbiddenPrincipal
    token, expires = chat_token.sign(
        settings.CHAT_TOKEN_SECRET,
        user_id=request.auth.pk,
        claim_id=inspection.claim_id,
        inspection_id=inspection.pk,
        ttl=settings.CHAT_TOKEN_TTL_SECONDS,
    )
    return {
        "ok": True,
        "result": {
            "token": token,
            "expires_at": datetime.datetime.fromtimestamp(expires, datetime.UTC).isoformat(),
        },
    }
