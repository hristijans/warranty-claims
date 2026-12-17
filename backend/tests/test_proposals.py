"""Chat Proposals: propose as the service, confirm as the Technician (Story 6.2)."""

from typing import Any

import pytest
from django.test import Client

from accounts.models import ROLE_TECHNICIAN, User
from claims.answering import value_hash
from claims.models import Answer, Claim, ClaimStatus, Evaluation, Inspection, Proposal
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

TOKEN = "Bearer test-service-token"


def _chat(ctx: Ctx, customer: Customer) -> tuple[Client, str, str]:
    """A technician, a chat inspection and the technician's user id."""
    tech, inspection = _setup(ctx, customer)
    Inspection.objects.filter(pk=inspection).update(mode="chat")
    return tech, inspection, str(Claim.objects.get().owner_id)


def _propose(
    inspection: str,
    fact: str,
    value: Any,
    seq: int,
    user: str | None,
    key: str = "p1",
    *,
    token: bool = True,
) -> Any:
    headers = {"Idempotency-Key": key}
    if token:
        headers["Authorization"] = TOKEN
    if user is not None:
        headers["X-On-Behalf-Of"] = user
    return Client().post(
        f"/api/internal/inspections/{inspection}/proposals",
        {"fact_id": fact, "raw_value": value, "expected_answer_seq": seq},
        content_type="application/json",
        headers=headers,
    )


def _confirm(client: Client, proposal: str, hash_: str, key: str = "c1") -> Any:
    return client.post(
        f"/api/proposals/{proposal}/confirm",
        {"normalized_value_hash": hash_},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _made(ctx: Ctx, customer: Customer) -> tuple[Client, str, str, dict[str, Any]]:
    tech, inspection, user = _chat(ctx, customer)
    response = _propose(inspection, "swollen", False, 0, user)
    assert response.status_code == 200, response.content
    return tech, inspection, user, response.json()["result"]


def test_a_valid_proposal_is_stored_pending_without_an_answer(ctx: Ctx, customer: Customer) -> None:
    _, inspection, _, result = _made(ctx, customer)
    proposal = Proposal.objects.get()
    assert (proposal.source, proposal.value, proposal.raw_value) == ("chat", False, False)
    assert (proposal.confirmed_at, proposal.answer_seq) == (None, 0)
    assert result["normalized_value_hash"] == value_hash(False) == proposal.value_hash
    assert result["status"] == "pending" and result["fact_id"] == "swollen"
    assert Answer.objects.count() == 0 and Inspection.objects.get().answer_seq == 0
    entry = AuditEntry.objects.get(command="proposal.propose")
    assert (entry.principal_kind, entry.on_behalf_of) == (
        "service",
        str(proposal.inspection.claim.owner_id),
    )
    assert entry.after is not None and "raw_value" not in entry.after and "value" not in entry.after


def test_a_number_is_normalized_with_its_unit(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user = _chat(ctx, customer)
    c1 = _propose(inspection, "swollen", False, 0, user).json()["result"]
    assert _confirm(tech, c1["id"], c1["normalized_value_hash"]).status_code == 200
    response = _propose(inspection, "volts", " 12.50 ", 1, user, key="p2")
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert (result["value"], result["unit"]) == ("12.50", "V")


def test_invalid_value_and_wrong_question_store_nothing(ctx: Ctx, customer: Customer) -> None:
    _, inspection, user = _chat(ctx, customer)
    bad = _propose(inspection, "swollen", "maybe", 0, user)
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "Validation")
    other = _propose(inspection, "volts", "12", 0, user, key="p2")
    assert (other.status_code, other.json()["error"]["code"]) == (409, "NotAskable")
    stale = _propose(inspection, "swollen", True, 5, user, key="p3")
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "StaleClaimState")
    assert Proposal.objects.count() == 0


def test_a_form_inspection_cannot_receive_proposals(ctx: Ctx, customer: Customer) -> None:
    _, inspection, user = _chat(ctx, customer)
    Inspection.objects.filter(pk=inspection).update(mode="form")
    response = _propose(inspection, "swollen", True, 0, user)
    assert response.json()["error"]["code"] == "Validation"
    assert Proposal.objects.count() == 0


@pytest.mark.parametrize("who", ["missing", "other", "admin"])
def test_the_on_behalf_user_must_be_the_owner(ctx: Ctx, customer: Customer, who: str) -> None:
    _, inspection, _ = _chat(ctx, customer)
    other = User.objects.create_user(
        username="x", password="pw-long-enough-1", role=ROLE_TECHNICIAN
    )
    user = {
        "missing": None,
        "other": str(other.pk),
        "admin": str(User.objects.filter(role="admin").values_list("pk", flat=True)[0]),
    }[who]
    response = _propose(inspection, "swollen", True, 0, user)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "ForbiddenPrincipal")
    assert Proposal.objects.count() == 0


def test_a_signed_in_user_cannot_propose(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user = _chat(ctx, customer)
    response = tech.post(
        f"/api/internal/inspections/{inspection}/proposals",
        {"fact_id": "swollen", "raw_value": True, "expected_answer_seq": 0},
        content_type="application/json",
        headers={"Idempotency-Key": "k", "X-On-Behalf-Of": user},
    )
    assert response.status_code in (401, 403)
    assert _propose(inspection, "swollen", True, 0, user, token=False).status_code in (401, 403)
    assert Proposal.objects.count() == 0


def test_confirm_commits_exactly_one_answer_and_re_evaluates(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, _, result = _made(ctx, customer)
    response = _confirm(tech, result["id"], result["normalized_value_hash"])
    assert response.status_code == 200, response.content
    assert response.json()["result"]["status"] == "confirmed"
    answer = Answer.objects.get()
    assert (answer.fact_id, answer.value, answer.seq) == ("swollen", False, 1)
    assert Inspection.objects.get().answer_seq == 1
    assert Evaluation.objects.filter(answer_seq=1, superseded_at__isnull=True).count() == 1
    assert Proposal.objects.get().confirmed_at is not None
    entry = AuditEntry.objects.get(command="proposal.confirm")
    assert entry.principal_kind == "user"
    # the form commits the same way, so the audit shape matches
    assert AuditEntry.objects.filter(target_type="inspection").exists()


def test_a_wrong_hash_commits_nothing(ctx: Ctx, customer: Customer) -> None:
    tech, _, _, result = _made(ctx, customer)
    response = _confirm(tech, result["id"], value_hash(True))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "Validation")
    assert Answer.objects.count() == 0 and Inspection.objects.get().answer_seq == 0


def test_a_service_token_or_another_user_cannot_confirm(ctx: Ctx, customer: Customer) -> None:
    _, _, user, result = _made(ctx, customer)
    path = f"/api/proposals/{result['id']}/confirm"
    body = {"normalized_value_hash": result["normalized_value_hash"]}
    service = Client().post(
        path,
        body,
        content_type="application/json",
        headers={"Idempotency-Key": "s", "Authorization": TOKEN, "X-On-Behalf-Of": user},
    )
    assert (service.status_code, service.json()["error"]["code"]) == (403, "ForbiddenPrincipal")
    stranger = Client()
    stranger.force_login(
        User.objects.create_user(username="t2", password="pw-long-enough-1", role=ROLE_TECHNICIAN)
    )
    other = _confirm(stranger, result["id"], result["normalized_value_hash"])
    assert (other.status_code, other.json()["error"]["code"]) == (403, "ForbiddenPrincipal")
    assert Answer.objects.count() == 0


def test_a_form_answer_in_between_makes_the_proposal_stale(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, _, result = _made(ctx, customer)
    assert _answer(tech, inspection, "q1", True, 0).status_code == 200
    assert Proposal.objects.get(pk=result["id"]).expired_at is not None
    response = _confirm(tech, result["id"], result["normalized_value_hash"])
    assert (response.status_code, response.json()["error"]["code"]) == (409, "StaleClaimState")
    assert Answer.objects.count() == 1
    shown = tech.get(f"/api/proposals/{result['id']}").json()["result"]
    assert shown["status"] == "expired"


def test_a_newer_proposal_supersedes_the_older_one(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user, first = _made(ctx, customer)
    second = _propose(inspection, "swollen", True, 0, user, key="p2").json()["result"]
    assert Proposal.objects.get(pk=first["id"]).expired_at is not None
    stale = _confirm(tech, first["id"], first["normalized_value_hash"])
    assert stale.json()["error"]["code"] == "StaleClaimState"
    assert _confirm(tech, second["id"], second["normalized_value_hash"], "c2").status_code == 200
    assert Answer.objects.get().value is True


def test_confirming_after_submit_is_closed_and_submit_expires_pending(
    ctx: Ctx, customer: Customer
) -> None:
    tech, inspection, user, result = _made(ctx, customer)
    Claim.objects.update(status=ClaimStatus.DECIDED)
    response = _confirm(tech, result["id"], result["normalized_value_hash"])
    assert (response.status_code, response.json()["error"]["code"]) == (409, "InspectionClosed")
    assert Answer.objects.count() == 0
    assert tech.get(f"/api/proposals/{result['id']}").json()["result"]["status"] == "expired"


def test_real_submit_expires_pending_proposals(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user = _chat(ctx, customer)
    first = _propose(inspection, "swollen", True, 0, user).json()["result"]
    assert _confirm(tech, first["id"], first["normalized_value_hash"]).status_code == 200
    # the swollen rule settles the claim; a leftover pending Proposal is none to confirm
    pending = Proposal.objects.create(
        inspection_id=inspection,
        question_id="q2",
        fact_id="volts",
        value="12",
        source="chat",
        answer_seq=1,
        value_hash=value_hash("12"),
    )
    submit = tech.post(
        f"/api/inspections/{inspection}/submit",
        {"expected_answer_seq": 1},
        content_type="application/json",
        headers={"Idempotency-Key": "sub"},
    )
    assert submit.status_code == 200, submit.content
    pending.refresh_from_db()
    assert pending.expired_at is not None


def test_replays_create_one_row(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user = _chat(ctx, customer)
    a = _propose(inspection, "swollen", False, 0, user)
    b = _propose(inspection, "swollen", False, 0, user)
    assert a.json() == b.json() and Proposal.objects.count() == 1
    result = a.json()["result"]
    c = _confirm(tech, result["id"], result["normalized_value_hash"])
    d = _confirm(tech, result["id"], result["normalized_value_hash"])
    assert c.json() == d.json() and Answer.objects.count() == 1
    assert AuditEntry.objects.filter(command="proposal.confirm").count() == 1


def test_confirming_twice_with_a_new_key_is_a_duplicate(ctx: Ctx, customer: Customer) -> None:
    tech, _, _, result = _made(ctx, customer)
    _confirm(tech, result["id"], result["normalized_value_hash"])
    again = _confirm(tech, result["id"], result["normalized_value_hash"], key="c2")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "Duplicate")
    assert Answer.objects.count() == 1


def test_the_display_reads_the_stored_record(ctx: Ctx, customer: Customer) -> None:
    tech, _, _, result = _made(ctx, customer)
    shown = tech.get(f"/api/proposals/{result['id']}").json()["result"]
    assert shown["value"] is False and shown["question_text"] == "Is the case swollen?"
    assert shown["status"] == "pending" and shown["unit"] is None
    stranger = Client()
    stranger.force_login(
        User.objects.create_user(username="t3", password="pw-long-enough-1", role=ROLE_TECHNICIAN)
    )
    assert stranger.get(f"/api/proposals/{result['id']}").status_code == 403
    assert tech.get("/api/proposals/999999").status_code == 404


def test_one_confirmation_never_confirms_two(ctx: Ctx, customer: Customer) -> None:
    tech, inspection, user = _chat(ctx, customer)
    first = _propose(inspection, "swollen", False, 0, user).json()["result"]
    _propose(inspection, "swollen", True, 0, user, key="p2")
    _confirm(tech, first["id"], first["normalized_value_hash"])
    assert Answer.objects.count() == 0
    assert Proposal.objects.filter(confirmed_at__isnull=False).count() == 0


def test_every_tool_target_is_a_registered_propose_command_and_never_a_user_command() -> None:
    from ai_service.agents.tools import PROPOSE_COMMANDS, TOOLS
    from commands.service import registered_commands

    for tool in TOOLS:
        if tool.kind == "propose":
            assert tool.target in registered_commands()
            assert tool.target.startswith("proposal.propose")
    assert PROPOSE_COMMANDS.isdisjoint({"proposal.confirm", "inspection.submit"})
    assert not any("confirm" in t.target or "submit" in t.target for t in TOOLS)


def _reject(client: Client, proposal: str, key: str = "r1") -> Any:
    return client.post(
        f"/api/proposals/{proposal}/reject",
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def test_reject_discards_the_proposal_and_writes_no_answer(ctx: Ctx, customer: Customer) -> None:
    tech, _, _, result = _made(ctx, customer)
    response = _reject(tech, result["id"])
    assert response.status_code == 200, response.content
    assert response.json()["result"]["status"] == "expired"
    assert Answer.objects.count() == 0 and Inspection.objects.get().answer_seq == 0
    assert Proposal.objects.get().expired_at is not None
    assert AuditEntry.objects.filter(command="proposal.reject").count() == 1
    # a rejected proposal can no longer be confirmed
    assert _confirm(tech, result["id"], result["normalized_value_hash"]).status_code == 409
    # rejecting again with a new key changes nothing
    assert _reject(tech, result["id"], "r2").status_code == 200


def test_reject_is_for_the_owner_technician_only(ctx: Ctx, customer: Customer) -> None:
    tech, _, user, result = _made(ctx, customer)
    anonymous = Client().post(
        f"/api/proposals/{result['id']}/reject",
        content_type="application/json",
        headers={"Idempotency-Key": "x"},
    )
    assert anonymous.status_code in (401, 403)
    service = Client().post(
        f"/api/proposals/{result['id']}/reject",
        content_type="application/json",
        headers={"Idempotency-Key": "y", "Authorization": TOKEN, "X-On-Behalf-Of": user},
    )
    assert service.status_code == 403
    assert Proposal.objects.get().expired_at is None


def test_a_confirmed_proposal_cannot_be_rejected(ctx: Ctx, customer: Customer) -> None:
    tech, _, _, result = _made(ctx, customer)
    assert _confirm(tech, result["id"], result["normalized_value_hash"]).status_code == 200
    assert _reject(tech, result["id"]).status_code == 409
    assert Answer.objects.count() == 1
