"""The outcome PDF: a plain white page built on demand, never stored (Story 7.2).

Everything in the page is escaped text chosen by code. WeasyPrint is given a fetcher that refuses
every URL, so a template or a value can never pull in a network or file resource.
"""

import logging
from html import escape
from typing import Any

from django.utils import timezone
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from customers.models import Customer

from .outcome_api import OutcomeOut

# The same four values as frontend/design/pdf-tokens.ts; a test keeps the two in step.
PDF_TOKENS = {
    "pdf-page": "#FFFFFF",
    "pdf-text": "#1A1A1A",
    "pdf-muted": "#555555",
    "pdf-rule": "#CCCCCC",
}

logger = logging.getLogger(__name__)


def _answer_text(a: Any) -> str:
    if a.file is not None:
        return str(a.file.name)
    value = a.value
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _css() -> str:
    t = PDF_TOKENS
    return f"""
    @page {{ size: A4; margin: 20mm; }}
    body {{ background: {t["pdf-page"]}; color: {t["pdf-text"]};
            font-family: sans-serif; font-size: 11pt; line-height: 1.45; }}
    header {{ display: flex; justify-content: space-between;
              border-bottom: 1px solid {t["pdf-rule"]};
              padding-bottom: 6pt; margin-bottom: 14pt; }}
    h1 {{ font-size: 18pt; margin: 0 0 8pt; }}
    h2 {{ font-size: 12pt; margin: 14pt 0 4pt; }}
    .mono {{ font-family: monospace; }}
    .muted {{ color: {t["pdf-muted"]}; }}
    ul {{ padding-left: 14pt; margin: 0; }}
    footer {{ margin-top: 20pt; border-top: 1px solid {t["pdf-rule"]}; padding-top: 6pt;
              color: {t["pdf-muted"]}; font-size: 9pt; }}
    """


def render_html(outcome: OutcomeOut, customer: Customer, decided_on: str, generated_at: str) -> str:
    """The page as HTML. Every inserted value goes through `escape`."""
    e = escape
    claim = outcome.claim
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        f"<title>Claim {e(claim.claim_id)}</title><style>{_css()}</style></head><body>",
        f"<header><strong class='mono'>{e(claim.claim_id)}</strong>"
        f"<span>{e(decided_on)}</span></header>",
        f"<h1>{e(outcome.message)}</h1>",
    ]
    if outcome.clause is not None:
        parts.append(
            "<h2>Policy clause</h2>"
            f"<p class='muted'>{e(outcome.clause.label)}, page {outcome.clause.page}</p>"
            f"<p>&ldquo;{e(outcome.clause.text)}&rdquo;</p>"
        )
    if outcome.answers:
        items = "".join(
            f"<li>{e(a.text)} {e(_answer_text(a))}{(' ' + e(a.unit)) if a.unit else ''}</li>"
            for a in outcome.answers
        )
        parts.append(f"<h2>Answers</h2><ul>{items}</ul>")
    parts.append(
        "<h2>Battery</h2>"
        f"<p>{e(claim.brand.name)} {e(claim.battery_type.name)}<br>"
        f"Serial number <span class='mono'>{e(claim.serial_number)}</span><br>"
        f"Purchased {e(claim.purchase_date)}</p>"
    )
    lines = [
        customer.name,
        customer.contact_person,
        customer.phone,
        customer.email,
        customer.address,
    ]
    details = "<br>".join(e(line) for line in lines if line)
    parts.append(f"<h2>Customer</h2><p>{details}</p>")
    parts.append(f"<footer>Generated {e(generated_at)}</footer></body></html>")
    return "".join(parts)


class RefusingFetcher(URLFetcher):
    """The restricted `url_fetcher`: no network, no file, no data."""

    def fetch(self, url: str, headers: Any = None) -> Any:
        logger.warning("Refused to fetch %s while building a PDF", url.split("?")[0][:80])
        raise ValueError("fetching is not allowed in an outcome PDF")


def render_pdf(html: str, fetcher: URLFetcher | None = None) -> bytes:
    pdf: bytes = HTML(
        string=html, base_url=None, url_fetcher=fetcher or RefusingFetcher()
    ).write_pdf()
    return pdf


def build_pdf(outcome: OutcomeOut, customer: Customer, decided_at: Any) -> bytes:
    now = timezone.now()
    html = render_html(
        outcome,
        customer,
        decided_at.date().isoformat(),
        now.strftime("%Y-%m-%d %H:%M UTC"),
    )
    return render_pdf(html)
