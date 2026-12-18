"""The outcome PDF (Story 7.2)."""

import io
import logging
import re
import socket
from pathlib import Path
from typing import Any

import pytest
from django.test import Client
from pypdf import PdfReader
from weasyprint.urls import URLFetcher

from accounts.models import ROLE_TECHNICIAN, User
from claims.models import Claim
from claims.outcome_pdf import PDF_TOKENS, render_html, render_pdf
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_answers import _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_outcome import _decided as _outcome_decided
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _decided(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech, _, claim = _outcome_decided(ctx, customer)
    return tech, str(claim.pk)


def _text(body: bytes) -> str:
    pages = PdfReader(io.BytesIO(body)).pages
    return " ".join(" ".join(page.extract_text().split()) for page in pages)


def test_a_decided_claim_downloads_a_plain_pdf_for_its_owner_and_an_admin(
    ctx: Ctx, customer: Customer, admin: Client, _storage: None
) -> None:
    tech, claim = _decided(ctx, customer)
    for who in (tech, admin):
        response = who.get(f"/api/claims/{claim}/outcome.pdf")
        assert response.status_code == 200, response.content
        assert response["Content-Type"] == "application/pdf"
        assert (
            response["Content-Disposition"]
            == f'attachment; filename="claim-CL-{int(claim):06d}.pdf"'
        )
        body = response.content
        assert body.startswith(b"%PDF")
        text = _text(body)
        assert f"CL-{int(claim):06d}" in text
        assert "Reject. The battery does not qualify under the policy." in text
        assert "Sam Secret" in text and "Generated" in text
        assert "Is the case swollen? No" in text
        assert "Admin" not in text and "reason" not in text.lower()


def test_an_open_or_awaiting_claim_has_no_pdf(ctx: Ctx, customer: Customer) -> None:
    tech, inspection = _setup(ctx, customer)
    claim = Claim.objects.get()
    response = tech.get(f"/api/claims/{claim.pk}/outcome.pdf")
    assert (response.status_code, response.json()["error"]["code"]) == (422, "Validation")
    Claim.objects.filter(pk=claim.pk).update(status="awaiting_admin_decision")
    assert tech.get(f"/api/claims/{claim.pk}/outcome.pdf").status_code == 422
    assert AuditEntry.objects.filter(command="claim.outcome_pdf").count() == 0


def test_another_technician_or_anonymous_gets_no_bytes(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    _, claim = _decided(ctx, customer)
    stranger = Client()
    stranger.force_login(
        User.objects.create_user(username="t9", password="pw-long-enough-1", role=ROLE_TECHNICIAN)
    )
    response = stranger.get(f"/api/claims/{claim}/outcome.pdf")
    assert response.status_code == 403 and response.json()["error"]["code"] == "ForbiddenPrincipal"
    assert Client().get(f"/api/claims/{claim}/outcome.pdf").status_code == 401


def test_one_audit_row_names_the_claim_and_actor_and_no_contact_values(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, claim = _decided(ctx, customer)
    assert tech.get(f"/api/claims/{claim}/outcome.pdf").status_code == 200
    row = AuditEntry.objects.get(command="claim.outcome_pdf")
    assert (row.target_type, row.target_id) == ("claim", claim)
    assert row.principal_id == str(User.objects.get(username="t1").pk)
    dump = f"{row.before} {row.after} {row.on_behalf_of}"
    for secret in ("Sam", customer.email, customer.phone, "Hidden"):
        assert secret not in dump


def test_markup_in_values_is_shown_as_text_and_nothing_is_fetched(
    ctx: Ctx, customer: Customer, _storage: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    tech, claim_id = _decided(ctx, customer)
    claim = Claim.objects.get(pk=claim_id)
    Customer.objects.filter(pk=customer.pk).update(name="<img src=http://x/a.png>")
    claim = Claim.objects.get(pk=claim_id)
    from claims.outcome_api import build_outcome

    outcome = build_outcome(claim)
    outcome.answers[0].text = "<img src=http://x/b.png>"
    html = render_html(outcome, Customer.objects.get(pk=customer.pk), "2026-12-18", "now")
    assert "<img" not in html and "&lt;img src=http://x/a.png&gt;" in html
    assert "&lt;img src=http://x/b.png&gt;" in html
    calls: list[str] = []

    class Spy(URLFetcher):
        def fetch(self, url: str, headers: Any = None) -> Any:
            calls.append(url)
            raise ValueError("no")

    def no_network(*a: Any, **k: Any) -> Any:
        raise AssertionError("a network connection was attempted")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    assert render_pdf(html, Spy()).startswith(b"%PDF")
    assert calls == []


@pytest.mark.parametrize("ref", ["http://example.invalid/x.png", "file:///etc/passwd"])
def test_a_template_reference_to_a_url_or_file_fails_to_load(
    ref: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        body = render_pdf(f"<html><body><p>x</p><img src='{ref}'></body></html>")
    assert body.startswith(b"%PDF")
    assert any("Refused to fetch" in r.getMessage() for r in caplog.records)


def test_the_pdf_tokens_match_the_design_file() -> None:
    source = (Path(__file__).resolve().parents[2] / "frontend/design/pdf-tokens.ts").read_text()
    declared = dict(re.findall(r"'(pdf-[a-z]+)': '(#[0-9A-Fa-f]{6})'", source))
    assert declared == PDF_TOKENS
