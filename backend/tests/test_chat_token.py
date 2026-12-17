"""Minting the chat stream token, and the AI service accepting it (Story 6.3)."""

import asyncio
import time
from typing import Any

import psycopg
import pytest
from django.test import Client

from accounts.models import ROLE_TECHNICIAN, User
from ai_service.chat.hub import EventHub
from ai_service.chat.service import ChatService
from ai_service.chat.token import TokenInvalid, verify
from ai_service.checkpoint import make_checkpointer
from ai_service.graphs.chat import Deps
from ai_service.views import ViewReader, open_pool
from claims.models import Claim, ClaimStatus, Inspection
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_ai_database_role import ai_conn  # noqa: F401
from tests.test_answers import _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

SECRET = "test-chat-secret"


def _mint(client: Client, inspection: str) -> Any:
    return client.post(f"/api/inspections/{inspection}/chat-token")


def _chat(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech, inspection = _setup(ctx, customer)
    Inspection.objects.filter(pk=inspection).update(mode="chat")
    return tech, inspection


def test_the_owner_gets_a_token_the_ai_service_accepts(ctx: Ctx, customer: Customer) -> None:
    tech, inspection = _chat(ctx, customer)
    before = AuditEntry.objects.count()
    response = _mint(tech, inspection)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    claims = verify(SECRET, result["token"])
    assert claims.inspection_id == int(inspection)
    assert claims.claim_id == Claim.objects.get().pk
    assert claims.user_id == Claim.objects.get().owner_id
    assert 0 < claims.expires_at - time.time() <= 300
    assert AuditEntry.objects.count() == before  # minting writes nothing
    with pytest.raises(TokenInvalid):
        verify("another-secret", result["token"])


@pytest.mark.parametrize(
    "case", ["other", "admin", "form", "closed", "deleted", "claim_deleted", "missing"]
)
def test_everyone_else_gets_no_token(ctx: Ctx, customer: Customer, case: str) -> None:
    tech, inspection = _chat(ctx, customer)
    client = tech
    if case == "other":
        client = Client()
        client.force_login(
            User.objects.create_user(
                username="t2", password="pw-long-enough-1", role=ROLE_TECHNICIAN
            )
        )
    elif case == "admin":
        client = Client()
        client.force_login(User.objects.filter(role="admin").first())
    elif case == "form":
        Inspection.objects.filter(pk=inspection).update(mode="form")
    elif case == "closed":
        Claim.objects.update(status=ClaimStatus.DECIDED)
    elif case == "deleted":
        Inspection.objects.filter(pk=inspection).update(deleted_at="2026-01-01T00:00:00Z")
    elif case == "claim_deleted":
        Claim.objects.update(deleted_at="2026-01-01T00:00:00Z")
    target = "999999" if case == "missing" else inspection
    response = _mint(client, target)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ForbiddenPrincipal"
    assert "token" not in response.content.decode()


def test_anonymous_gets_401_and_csrf_is_enforced(ctx: Ctx, customer: Customer) -> None:
    tech, inspection = _chat(ctx, customer)
    assert _mint(Client(), inspection).status_code == 401
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(User.objects.get(pk=Claim.objects.get().owner_id))
    assert _mint(strict, inspection).status_code == 403


def test_without_a_secret_minting_fails_closed(ctx: Ctx, customer: Customer, settings: Any) -> None:
    tech, inspection = _chat(ctx, customer)
    settings.CHAT_TOKEN_SECRET = ""
    response = _mint(tech, inspection)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "Transient")


@pytest.mark.django_db(transaction=True)
def test_the_stream_shows_the_current_question_from_the_real_views(
    ctx: Ctx, customer: Customer, monkeypatch: pytest.MonkeyPatch, ai_conn: psycopg.Connection[Any]
) -> None:
    from django.db import connection

    from tests.test_ai_database_role import PASSWORD, ROLE

    db = connection.settings_dict
    for name, value in {
        "POSTGRES_HOST": db["HOST"],
        "POSTGRES_PORT": str(db["PORT"]),
        "POSTGRES_DB": db["NAME"],
        "POSTGRES_AI_USER": ROLE,
        "POSTGRES_AI_PASSWORD": PASSWORD,
    }.items():
        monkeypatch.setenv(name, value)
    tech, inspection = _chat(ctx, customer)
    claims = verify(SECRET, _mint(tech, inspection).json()["result"]["token"])

    async def work() -> list[str]:
        pool = open_pool()
        await pool.open(wait=True)
        try:
            reader = ViewReader(pool)
            deps = Deps(reader, None, None, lambda *_: None)  # type: ignore[arg-type]
            service = ChatService.create(make_checkpointer(pool), deps, EventHub())
            stream = service.stream(claims)
            first = await anext(stream)
            await stream.aclose()
            return [first]
        finally:
            await pool.close()

    (frame,) = asyncio.run(work())
    assert "Is the case swollen?" in frame and "event: agent_message" in frame
