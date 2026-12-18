"""Review and decide an escalated claim (Admin only). Wording comes from code, never a model."""

import re
from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, Router, Schema
from notifications.models import CLAIM_DECIDED
from notifications.service import notify

from accounts.models import ROLE_ADMIN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.service import CommandContext, error_response, register_command, run_command
from engine import EscalationReason, Rule

from . import answering
from .answer_api import AnsweredOut, _state
from .clause_lookup import QuotedClauseOut, clause_list
from .common import ClaimEnvelope, ClaimOut
from .common import out as _out
from .common import pk as _pk
from .models import Claim, ClaimStatus, DecidedBy, Decision, Evaluation

router = Router()
CLAIM_DECIDE = register_command("claim.decide")
_admin = require_role(ROLE_ADMIN)
MAX_REASON = 500

# One sentence per value of the closed reason set. A test fails if a reason has none.
REASON_SENTENCES: dict[str, str] = {
    EscalationReason.GAP: "{fact} of {value} falls between two policy ranges.",
    EscalationReason.CONFLICT: (
        "More than one policy rule applies and they point to different outcomes."
    ),
    EscalationReason.UNRESOLVED_FACT: (
        "{fact} could not be settled, so the policy rules could not be checked."
    ),
    EscalationReason.MISSING_EVIDENCE: "Evidence for {fact} is missing.",
    EscalationReason.RULE: "A policy rule requires an administrator to decide this claim.",
    EscalationReason.NO_SUPPORTING_CLAUSE: "The rule that applies has no supporting policy clause.",
}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sentence_for(reason: str, fact: str | None, value: str | None) -> str:
    template = REASON_SENTENCES.get(reason, "This claim needs an administrator to decide it.")
    return template.format(
        fact=fact or "An answer", value=value if value is not None else "the given value"
    )


class InvolvedFact(Schema):
    id: str
    name: str
    answer: str | None


class InvolvedRule(Schema):
    id: str
    outcome: str
    clause: QuotedClauseOut | None


class CustomerDetail(Schema):
    id: str
    name: str
    contact_person: str
    phone: str
    email: str
    address: str


class EscalationOut(Schema):
    claim: ClaimOut
    customer: CustomerDetail
    technician: str
    waiting_since: str | None
    reason: str
    sentence: str
    facts: list[InvolvedFact]
    rules: list[InvolvedRule]
    answers: list[AnsweredOut]


class EscalationEnvelope(Schema):
    ok: Literal[True]
    result: EscalationOut


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def rule_clauses(claim: Claim, rules: list[Rule]) -> dict[str, QuotedClauseOut | None]:
    """The quoted source clause of each Rule, read from the stored policy text."""
    clauses, spans = clause_list(claim.policy_version.upload)
    by_id = {c.id: c for c in clauses}
    found: dict[str, QuotedClauseOut | None] = {}
    for rule in rules:
        ref = rule.source_clause
        clause_id = spans.get((ref.char_start, ref.char_end))
        ok = clause_id is not None and str(ref.document_id) == str(claim.policy_version.upload_id)
        found[rule.id] = by_id.get(clause_id or "") if ok else None
    return found


def current_escalation(claim: Claim) -> Evaluation | None:
    found: Evaluation | None = (
        Evaluation.objects.select_related("inspection")
        .filter(claim=claim, kind="escalation", superseded_at__isnull=True)
        .order_by("-created_at", "-id")
        .first()
    )
    return found


def _live_claim(claim_id: str) -> Claim:
    pk = _pk(claim_id)
    claim = (
        Claim.objects.select_related(
            "brand", "battery_type", "customer", "owner", "policy_version__upload"
        )
        .filter(pk=pk)
        .first()
        if pk
        else None
    )
    if claim is None:
        raise Http404
    found: Claim = claim
    return found


@router.get(
    "/claims/{claim_id}/escalation",
    response={200: EscalationEnvelope, 409: ErrorEnvelope},
    auth=_admin,
)
def escalation_review(request: HttpRequest, claim_id: str) -> HttpResponse | dict[str, Any]:
    claim = _live_claim(claim_id)
    evaluation = current_escalation(claim)
    if claim.status != ClaimStatus.AWAITING_ADMIN_DECISION or evaluation is None:
        return error_response(CommandError(ErrorCode.STALE_CLAIM_STATE, "This claim has changed."))
    rule_set = answering.rule_set_of(claim)
    state = _state(evaluation.inspection)
    values = {a.question_id: a for a in state.answered}
    by_fact = {q.fact_id: values.get(q.id) for q in rule_set.questions}
    facts = {f.id: f for f in rule_set.facts}
    involved_facts = [
        InvolvedFact(
            id=fid,
            name=facts[fid].name,
            answer=_text(found.value) if (found := by_fact.get(fid)) is not None else None,
        )
        for fid in evaluation.detail.get("fact_ids", [])
        if fid in facts
    ]
    rules = [r for r in rule_set.rules if r.id in set(evaluation.detail.get("rule_ids", []))]
    quoted = rule_clauses(claim, rules)
    first = involved_facts[0] if involved_facts else None
    reason = str(evaluation.detail.get("reason", ""))
    customer = claim.customer
    return {
        "ok": True,
        "result": EscalationOut(
            claim=_out(claim),
            customer=CustomerDetail(
                id=str(customer.pk),
                name=customer.name,
                contact_person=customer.contact_person,
                phone=customer.phone,
                email=customer.email,
                address=customer.address,
            ),
            technician=claim.owner.username,
            waiting_since=claim.escalated_at.isoformat() if claim.escalated_at else None,
            reason=reason,
            sentence=sentence_for(
                reason, first.name if first else None, first.answer if first else None
            ),
            facts=involved_facts,
            rules=[
                InvolvedRule(id=r.id, outcome=str(r.outcome), clause=quoted[r.id]) for r in rules
            ],
            answers=state.answered,
        ),
    }


class DecideIn(Schema):
    outcome: Literal["replace", "repair", "reject"]
    reason: str = ""


@router.post(
    "/claims/{claim_id}/decide",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def decide_claim(
    request: HttpRequest,
    claim_id: str,
    payload: DecideIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        reason = _CONTROL.sub("", payload.reason).strip()
        if len(reason) > MAX_REASON:
            raise validation_error(f"The reason can be at most {MAX_REASON} characters.")
        pk = _pk(claim_id)
        claim = (
            Claim.all_objects.select_for_update(of=("self",))
            .select_related("brand", "battery_type", "customer", "owner")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if claim is None or claim.deleted_at is not None:
            raise Http404
        if claim.status != ClaimStatus.AWAITING_ADMIN_DECISION:
            raise CommandError(ErrorCode.STALE_CLAIM_STATE, "This claim has changed.")
        if Decision.objects.filter(claim=claim).exists():
            raise CommandError(ErrorCode.DUPLICATE, "This claim already has a decision.")
        evaluation = current_escalation(claim)
        if evaluation is None:
            raise CommandError(ErrorCode.STALE_CLAIM_STATE, "This claim has changed.")
        made = Decision.objects.create(
            claim=claim,
            evaluation=evaluation,
            outcome=payload.outcome,
            decided_by=DecidedBy.ADMIN,
            reason=reason,
        )
        claim.status = ClaimStatus.DECIDED
        claim.save(update_fields=["status"])
        notify(
            [claim.owner],
            CLAIM_DECIDED,
            str(claim.pk),
            f"Claim {claim.claim_id}: {payload.outcome.capitalize()}",
        )
        ctx.audit(
            target_type="decision",
            target_id=str(made.pk),
            before=None,
            after={
                "claim_id": str(claim.pk),
                "outcome": made.outcome,
                "decided_by": made.decided_by,
                "has_reason": bool(reason),
            },
        )
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before={"status": str(ClaimStatus.AWAITING_ADMIN_DECISION)},
            after={"status": str(ClaimStatus.DECIDED)},
        )
        return _out(claim)

    return run_command(
        request,
        CLAIM_DECIDE,
        {"claim_id": claim_id, **payload.model_dump()},
        idempotency_key,
        handle,
    )
