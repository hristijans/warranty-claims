"""HTTP surface of the chat: an SSE stream and a message endpoint, both token-authenticated."""

from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ai_service import config

from .events import AuthExpired, ErrorEvent
from .service import ChatService, Refused
from .token import TokenClaims, TokenExpired, TokenInvalid, verify

router = APIRouter(prefix="/chat")


class MessageIn(BaseModel):
    message_id: str
    text: str


class Accepted(BaseModel):
    message_id: str
    duplicate: bool


def _service(request: Request) -> ChatService | None:
    service: ChatService | None = getattr(request.app.state, "chat", None)
    return service


def _authorise(authorization: str | None, inspection_id: int) -> TokenClaims | JSONResponse:
    scheme, _, presented = (authorization or "").partition(" ")
    try:
        if scheme != "Bearer" or not presented:
            raise TokenInvalid("missing")
        claims = verify(config.chat_token_secret(), presented)
    except TokenExpired:
        return JSONResponse(AuthExpired().model_dump(), status_code=401)
    except TokenInvalid:
        return JSONResponse(
            ErrorEvent(code="invalid", message="Not signed in to this chat.").model_dump(),
            status_code=401,
        )
    if claims.inspection_id != inspection_id:
        return JSONResponse(
            ErrorEvent(code="invalid", message="Not signed in to this chat.").model_dump(),
            status_code=401,
        )
    return claims


def _unavailable() -> JSONResponse:
    event = ErrorEvent(code="unavailable", message="Chat is not available right now.")
    return JSONResponse(event.model_dump(), status_code=503)


class Status(BaseModel):
    available: bool


@router.get("/status")
async def status(request: Request) -> Status:
    """Is chat worth offering right now? Carries no data about any claim, so it needs no token."""
    service = _service(request)
    return Status(available=service is not None and await service.available())


@router.get("/{inspection_id}/stream", response_model=None)
async def stream(
    request: Request,
    inspection_id: int,
    authorization: Annotated[str | None, Header()] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse | JSONResponse:
    auth = _authorise(authorization, inspection_id)
    if isinstance(auth, JSONResponse):
        return auth
    service = _service(request)
    if service is None:
        return _unavailable()
    try:
        await service._check_live(auth)  # refuse before the stream starts
    except Refused as refused:
        return JSONResponse(refused.event.model_dump(), status_code=refused.status)
    after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    return StreamingResponse(
        service.stream(auth, after),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{inspection_id}/messages", response_model=None, status_code=202)
async def post_message(
    request: Request,
    inspection_id: int,
    body: MessageIn,
    authorization: Annotated[str | None, Header()] = None,
) -> Accepted | JSONResponse:
    auth = _authorise(authorization, inspection_id)
    if isinstance(auth, JSONResponse):
        return auth
    service = _service(request)
    if service is None:
        return _unavailable()
    try:
        fresh = await service.post_message(auth, body.message_id, body.text)
    except Refused as refused:
        return JSONResponse(refused.event.model_dump(), status_code=refused.status)
    return Accepted(message_id=body.message_id, duplicate=not fresh)


@router.post("/{inspection_id}/resume", response_model=None, status_code=202)
async def resume(
    request: Request,
    inspection_id: int,
    authorization: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Ids only: a confirmation committed in Django. The graph re-reads state to decide."""
    auth = _authorise(authorization, inspection_id)
    if isinstance(auth, JSONResponse):
        return auth
    service = _service(request)
    if service is None:
        return _unavailable()
    try:
        await service.resume(auth)
    except Refused as refused:
        return JSONResponse(refused.event.model_dump(), status_code=refused.status)
    return JSONResponse({"resumed": True}, status_code=202)


@router.post("/{inspection_id}/reject", response_model=None, status_code=202)
async def reject(
    request: Request,
    inspection_id: int,
    authorization: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Ids only: the pending value was discarded in Django; the Question is asked again."""
    auth = _authorise(authorization, inspection_id)
    if isinstance(auth, JSONResponse):
        return auth
    service = _service(request)
    if service is None:
        return _unavailable()
    try:
        await service.reject(auth)
    except Refused as refused:
        return JSONResponse(refused.event.model_dump(), status_code=refused.status)
    return JSONResponse({"resumed": True}, status_code=202)
