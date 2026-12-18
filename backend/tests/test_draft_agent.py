"""The drafting agent's commands, run lifecycle and Draft again (Stories 9.1-9.3)."""

from typing import Any

import pytest
from django.test import Client
from notifications.models import Notification

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from catalog.models import BatteryType, Brand, Category
from commands.models import AuditEntry, IdempotencyRecord
from policies import drafting, enqueue
from policies.models import (
    DraftedItem,
    DraftRun,
    GuidanceText,
    PolicyUpload,
    PolicyVersion,
    ReviewMark,
    UploadStatus,
    VersionStatus,
    WorklistItem,
)
from tests.test_clauses import (  # noqa: F401  (fixtures)
    _make_upload,
    _post,
    _source,
    _storage,
    admin,
    technician,
)

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

TOKEN = "Bearer test-service-token"
NUMBER = {
    "name": "Voltage",
    "type": "number",
    "unit": "V",
    "valid_range": {"lower": "0", "upper": "15", "lower_closed": True, "upper_closed": True},
}


def _cond(fact: str, lower: str = "11", upper: str = "13") -> dict[str, Any]:
    term = {
        "kind": "range",
        "fact_id": fact,
        "interval": {"lower": lower, "upper": upper, "lower_closed": True, "upper_closed": False},
    }
    return {"kind": "and", "operands": [term]}


class Agent:
    """A drafting run opened the way extraction opens one, plus the calls the service makes."""

    def __init__(self, status: str = str(UploadStatus.INGESTING)) -> None:
        self.upload = _make_upload(status=status)
        self.version = PolicyVersion.objects.get(upload=self.upload)
        self.admin_id = str(self.upload.uploaded_by_id)
        self.base = f"/api/internal/policy-drafts/{self.upload.pk}"
        self.run = drafting.open_run(self.version, self.admin_id, self.upload)
        self.n = 0
        self.clauses = _clauses(self)

    def key(self) -> str:
        self.n += 1
        return f"agent-{self.n}"

    def post(
        self,
        path: str,
        body: dict[str, Any],
        *,
        key: str | None = None,
        on_behalf_of: str | None = None,
        run_id: str | None = None,
    ) -> Any:
        body = {"run_id": run_id or self.run.run_id, "prompt_id": "policy_draft.v1", **body}
        return Client().post(
            f"{self.base}/{path}",
            body,
            content_type="application/json",
            headers={
                "Authorization": TOKEN,
                "Idempotency-Key": key or self.key(),
                "X-On-Behalf-Of": on_behalf_of or self.admin_id,
            },
        )

    def fact(self, body: dict[str, Any] = NUMBER, **kw: Any) -> str:
        response = self.post("facts", body, **kw)
        assert response.status_code == 200, response.content
        return str(response.json()["result"]["item_id"])

    def rule(self, fact: str, clause: int = 0, lower: str = "11", **kw: Any) -> Any:
        condition = _cond(fact, lower)
        return self.post(
            "rules",
            {"condition": condition, "outcome": "reject", "clause_id": self.clauses[clause]["id"]},
            **kw,
        )


def _clauses(agent: Agent) -> list[dict[str, Any]]:
    response = Client().get(
        f"{agent.base}/context?run_id={agent.run.run_id}",
        headers={"Authorization": TOKEN, "X-On-Behalf-Of": agent.admin_id},
    )
    assert response.status_code == 200, response.content
    result: list[dict[str, Any]] = response.json()["result"]["clauses"]
    return result


@pytest.fixture(autouse=True)
def _no_broker(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    sent: list[tuple[Any, ...]] = []
    monkeypatch.setattr(enqueue, "send_draft_task", lambda *a: sent.append(a))
    return sent


def _mark_reviewed(version: PolicyVersion, item_id: str, kind: str) -> None:
    from engine import content_hash
    from policies import ruleset as logic

    version.refresh_from_db()
    rule_set = logic.load(version.rule_set)
    pool = rule_set.rules if kind == "rule" else rule_set.questions
    item = next(i for i in pool if i.id == item_id)
    ReviewMark.objects.create(
        version=version, item_id=item_id, kind=kind, reviewed_hash=content_hash(item), marked_by="1"
    )


def test_context_reads_clause_text_from_storage() -> None:
    agent = Agent()
    assert [c["label"] for c in agent.clauses] == ["C1", "C2", "C3"]
    assert agent.clauses[1]["text"] == "Beta clause two."


def test_propose_creates_marked_items_and_audits_the_actor() -> None:
    agent = Agent()
    fact = agent.fact()
    response = agent.rule(fact)
    assert response.status_code == 200, response.content
    rule_id = response.json()["result"]["item_id"]
    drafted = {(d.kind, d.item_id) for d in DraftedItem.objects.all()}
    assert drafted == {("fact", fact), ("rule", rule_id)}
    entry = AuditEntry.objects.get(command="draft.propose_rule")
    assert (entry.principal_kind, entry.principal_id) == ("service", "ai_service")
    assert entry.on_behalf_of == agent.admin_id
    assert entry.after is not None
    assert (
        entry.after["run_id"] == agent.run.run_id and entry.after["prompt_id"] == "policy_draft.v1"
    )
    assert not any("clause two" in str(e.after) for e in AuditEntry.objects.all())
    assert ReviewMark.objects.count() == 0  # nothing the agent writes is reviewed


def test_question_guidance_and_flag_commands() -> None:
    agent = Agent()
    fact = agent.fact()
    q = agent.post(
        "questions",
        {"text": "What is the voltage?", "fact_id": fact, "clause_id": agent.clauses[0]["id"]},
    )
    assert q.status_code == 200 and q.json()["result"]["status"] == "created"
    g = agent.post("guidance", {"clause_id": agent.clauses[2]["id"]})
    assert g.status_code == 200 and GuidanceText.objects.count() == 1
    assert GuidanceText.objects.get().created_by == "ai_service"
    qid = q.json()["result"]["item_id"]
    f = agent.post("ambiguities", {"item_id": qid, "note": "Unclear which voltage applies"})
    assert f.status_code == 200
    flag = WorklistItem.objects.get()
    assert (flag.item_id, flag.resolved, flag.created_by) == (qid, False, "ai_service")


def test_invalid_payloads_create_nothing() -> None:
    agent = Agent()
    fact = agent.fact()
    before = (AuditEntry.objects.count(), PolicyVersion.objects.get().rule_set)
    bad_clause = agent.post(
        "rules",
        {
            "condition": _cond(fact),
            "outcome": "reject",
            "clause_id": "99999",
        },
    )
    unknown_fact = agent.rule("f-nope")
    no_clause = agent.post("questions", {"text": "Q?", "fact_id": fact, "clause_id": ""})
    for response in (bad_clause, unknown_fact, no_clause):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "Validation"
    assert "source clause" in bad_clause.json()["error"]["message"]
    assert "source clause" in no_clause.json()["error"]["message"]
    assert (AuditEntry.objects.count(), PolicyVersion.objects.get().rule_set) == before


def test_a_version_that_is_not_editable_is_refused() -> None:
    agent = Agent()
    fact = agent.fact()
    PolicyVersion.objects.filter(pk=agent.version.pk).update(status=VersionStatus.APPROVED)
    for response in (agent.rule(fact), agent.post("facts", {**NUMBER, "name": "Other"})):
        assert response.status_code == 422 and response.json()["error"]["code"] == "Validation"


def test_a_closed_run_or_a_wrong_principal_cannot_write() -> None:
    agent = Agent()
    stranger = agent.post("facts", NUMBER, run_id="not-a-run")
    assert stranger.status_code == 422
    tech = User.objects.create_user(username="t", password="x", role=ROLE_TECHNICIAN)
    forbidden = agent.post("facts", NUMBER, on_behalf_of=str(tech.pk))
    nobody = Client().post(
        f"{agent.base}/facts",
        {"run_id": agent.run.run_id, "prompt_id": "p", **NUMBER},
        content_type="application/json",
        headers={"Authorization": TOKEN, "Idempotency-Key": "k"},
    )
    assert forbidden.status_code == 403 and nobody.status_code == 403
    assert PolicyVersion.objects.get().rule_set.get("facts") in (None, [])


def test_a_user_session_cannot_call_the_agent_commands(admin: Client) -> None:
    agent = Agent()
    response = admin.post(
        f"{agent.base}/facts",
        {"run_id": agent.run.run_id, "prompt_id": "p", **NUMBER},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k",
    )
    assert response.status_code == 403


def test_replay_returns_the_stored_response_and_writes_once() -> None:
    agent = Agent()
    fact = agent.fact()
    one = agent.rule(fact, key="same")
    two = agent.rule(fact, key="same")
    assert one.json() == two.json()
    assert AuditEntry.objects.filter(command="draft.propose_rule").count() == 1
    assert DraftedItem.objects.filter(kind="rule").count() == 1
    assert IdempotencyRecord.objects.filter(command="draft.propose_rule").count() == 1


def test_agent_cannot_change_a_reviewed_or_hand_written_item() -> None:
    agent = Agent()
    fact = agent.fact()
    rule_id = agent.rule(fact).json()["result"]["item_id"]
    _mark_reviewed(agent.version, rule_id, "rule")
    condition = _cond(fact, "1", "2")
    before = PolicyVersion.objects.get().rule_set
    refused = agent.post(
        "rules",
        {
            "condition": condition,
            "outcome": "repair",
            "clause_id": agent.clauses[1]["id"],
            "item_id": rule_id,
        },
    )
    assert refused.status_code == 422 and PolicyVersion.objects.get().rule_set == before
    ReviewMark.objects.all().delete()
    DraftedItem.objects.filter(item_id=rule_id).delete()  # now it reads as hand-written
    assert (
        agent.post(
            "rules",
            {
                "condition": condition,
                "outcome": "repair",
                "clause_id": agent.clauses[1]["id"],
                "item_id": rule_id,
            },
        ).status_code
        == 422
    )
    DraftedItem.objects.create(version=agent.version, run=agent.run, kind="rule", item_id=rule_id)
    ok = agent.post(
        "rules",
        {
            "condition": condition,
            "outcome": "repair",
            "clause_id": agent.clauses[1]["id"],
            "item_id": rule_id,
        },
    )
    assert ok.status_code == 200 and ok.json()["result"]["status"] == "updated"
    assert ReviewMark.objects.count() == 0  # a write by the agent stores no reviewed hash


def test_finish_moves_to_ready_notifies_once_and_a_replay_adds_nothing() -> None:
    agent = Agent()
    assert PolicyUpload.objects.get().status == UploadStatus.INGESTING
    body = {"outcome": "success", "mode": "full", "prompt_id": "policy_draft.v1"}

    def finish(key: str) -> Any:
        return Client().post(
            f"{agent.base}/runs/{agent.run.run_id}/finish",
            body,
            content_type="application/json",
            headers={
                "Authorization": TOKEN,
                "Idempotency-Key": key,
                "X-On-Behalf-Of": agent.admin_id,
            },
        )

    assert finish("f1").status_code == 200
    assert finish("f1").status_code == 200
    assert finish("f2").status_code == 200  # a second finish of a closed run changes nothing
    assert PolicyUpload.objects.get().status == UploadStatus.READY_FOR_REVIEW
    assert Notification.objects.filter(kind="policy_ready").count() == 1
    run = DraftRun.objects.get()
    assert (run.status, run.mode) == ("succeeded", "full")
    assert agent.post("facts", NUMBER).status_code == 422  # the run is closed


def test_a_failed_run_still_reaches_ready_and_shows_on_the_review(admin: Client) -> None:
    agent = Agent()
    Client().post(
        f"{agent.base}/runs/{agent.run.run_id}/finish",
        {"outcome": "failed", "reason": "model"},
        content_type="application/json",
        headers={"Authorization": TOKEN, "Idempotency-Key": "f", "X-On-Behalf-Of": agent.admin_id},
    )
    assert PolicyUpload.objects.get().status == UploadStatus.READY_FOR_REVIEW
    assert Notification.objects.filter(kind="policy_ready").count() == 1
    admin.force_login(User.objects.get(pk=agent.admin_id))
    shown = admin.get(f"/api/policy-uploads/{agent.upload.pk}/rule-set").json()["result"]
    assert shown["draft"]["status"] == "failed"


def test_review_marks_ai_items_and_edits(admin: Client) -> None:
    agent = Agent()
    fact = agent.fact()
    rule_id = agent.rule(fact).json()["result"]["item_id"]
    guidance = agent.post("guidance", {"clause_id": agent.clauses[2]["id"]})
    assert guidance.status_code == 200
    Client().post(
        f"{agent.base}/runs/{agent.run.run_id}/finish",
        {"outcome": "success", "mode": "full"},
        content_type="application/json",
        headers={"Authorization": TOKEN, "Idempotency-Key": "f", "X-On-Behalf-Of": agent.admin_id},
    )
    admin.force_login(User.objects.get(pk=agent.admin_id))
    shown = admin.get(f"/api/policy-uploads/{agent.upload.pk}/rule-set").json()["result"]
    rule = shown["rules"][0]
    assert (
        rule["drafted_by_ai"] is True and rule["ai_edited"] is False and rule["reviewed"] is False
    )
    assert shown["draft"]["mode"] == "full"
    edit = {
        "condition": rule["condition"],
        "outcome": "repair",
        "clause_id": agent.clauses[0]["id"],
        "expected_hash": rule["content_hash"],
    }
    done = admin.put(
        f"/api/policy-uploads/{agent.upload.pk}/rules/{rule_id}",
        edit,
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="e1",
    )
    assert done.status_code == 200, done.content
    edited = done.json()["result"]["rules"][0]
    assert edited["drafted_by_ai"] is True and edited["ai_edited"] is True
    assert edited["clause"] is not None  # the clause link is kept
    source = admin.get(f"/api/policy-uploads/{agent.upload.pk}/source").json()["result"]["clauses"]
    assert [c["guidance_drafted"] for c in source] == [False, False, True]


def _run_to_ready(agent: Agent) -> None:
    Client().post(
        f"{agent.base}/runs/{agent.run.run_id}/finish",
        {"outcome": "success", "mode": "full"},
        content_type="application/json",
        headers={
            "Authorization": TOKEN,
            "Idempotency-Key": f"f-{agent.run.run_id}",
            "X-On-Behalf-Of": agent.admin_id,
        },
    )


def test_draft_again_replaces_unreviewed_ai_items_and_keeps_the_rest(
    admin: Client, settings: Any
) -> None:
    settings.POLICY_DRAFTING_ENABLED = True
    agent = Agent()
    fact = agent.fact()
    kept = agent.rule(fact, clause=0, lower="11").json()["result"]["item_id"]
    replaced = agent.rule(fact, clause=1, lower="5").json()["result"]["item_id"]
    q = agent.post(
        "questions", {"text": "Voltage?", "fact_id": fact, "clause_id": agent.clauses[0]["id"]}
    ).json()["result"]["item_id"]
    agent.post("guidance", {"clause_id": agent.clauses[2]["id"]})
    _run_to_ready(agent)
    admin.force_login(User.objects.get(pk=agent.admin_id))
    base = f"/api/policy-uploads/{agent.upload.pk}"
    # A hand-written rule the Admin adds, and a mark on the first AI rule.
    condition = _cond(fact, "0", "2")
    hand = admin.post(
        f"{base}/rules",
        {"condition": condition, "outcome": "reject", "clause_id": agent.clauses[0]["id"]},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="h1",
    ).json()["result"]["rules"][-1]["id"]
    _mark_reviewed(agent.version, kept, "rule")
    Notification.objects.filter(kind="policy_ready").update(read_at="2026-01-01T00:00:00Z")

    again = admin.post(
        f"{base}/draft-again", content_type="application/json", HTTP_IDEMPOTENCY_KEY="d1"
    )
    assert again.status_code == 200, again.content
    ids = {r["id"] for r in again.json()["result"]["rules"]}
    assert kept in ids and hand in ids and replaced not in ids
    assert {
        x["id"] for x in again.json()["result"]["questions"]
    } == set()  # unreviewed AI question gone
    assert GuidanceText.objects.count() == 0 and q
    assert again.json()["result"]["draft"]["status"] == "running"
    assert (
        admin.post(
            f"{base}/draft-again", content_type="application/json", HTTP_IDEMPOTENCY_KEY="d2"
        ).status_code
        == 422
    )

    new_run = DraftRun.objects.get(status="running")
    again_agent = Agent.__new__(Agent)
    again_agent.upload, again_agent.version, again_agent.admin_id = (
        agent.upload,
        agent.version,
        agent.admin_id,
    )
    again_agent.base, again_agent.run, again_agent.n, again_agent.clauses = (
        agent.base,
        new_run,
        50,
        agent.clauses,
    )
    # A copy of the reviewed rule is skipped and flagged on the original.
    dup = again_agent.rule(fact, clause=0, lower="11")
    assert dup.json()["result"]["status"] == "skipped" and dup.json()["result"]["item_id"] == kept
    assert WorklistItem.objects.get(item_id=kept).note == drafting.DUPLICATE_NOTE
    _run_to_ready(again_agent)
    notice = Notification.objects.get(kind="policy_ready")
    assert notice.read_at is None  # told again


def test_draft_again_needs_an_admin_and_the_setting(
    admin: Client, technician: Client, settings: Any
) -> None:
    agent = Agent(status=str(UploadStatus.READY_FOR_REVIEW))
    DraftRun.objects.all().delete()
    path = f"/api/policy-uploads/{agent.upload.pk}/draft-again"
    settings.POLICY_DRAFTING_ENABLED = True
    assert (
        technician.post(path, content_type="application/json", HTTP_IDEMPOTENCY_KEY="t").status_code
        == 403
    )
    assert Client().post(
        path, content_type="application/json", HTTP_IDEMPOTENCY_KEY="t"
    ).status_code in (401, 403)
    settings.POLICY_DRAFTING_ENABLED = False
    assert (
        admin.post(path, content_type="application/json", HTTP_IDEMPOTENCY_KEY="a").status_code
        == 422
    )


def test_extraction_hands_over_to_drafting_when_enabled(
    settings: Any,
    monkeypatch: pytest.MonkeyPatch,
    _no_broker: list[tuple[Any, ...]],
    django_capture_on_commit_callbacks: Any,
) -> None:
    from tests import test_policies as tp  # noqa: PLC0415

    settings.POLICY_DRAFTING_ENABLED = True
    monkeypatch.setattr(enqueue, "send_extract_task", lambda *a: None)
    category = Category.objects.create(name="Batteries")
    brand = Brand.objects.create(name="Yuasa")
    types = [BatteryType.objects.create(name="N40", brand=brand, category=category)]
    admin = tp._client(ROLE_ADMIN)
    with django_capture_on_commit_callbacks(execute=True):
        upload_id, attempt = tp._create(admin, brand, types)
    with django_capture_on_commit_callbacks(execute=True):
        response = tp._result(
            Client(), upload_id, attempt.pk, outcome="success", text=tp.LONG_TEXT, page_offsets=[0]
        )
    assert response.status_code == 200, response.content
    upload = PolicyUpload.objects.get()
    assert upload.status == UploadStatus.INGESTING
    assert Notification.objects.count() == 0
    run = DraftRun.objects.get()
    assert _no_broker == [(upload.pk, run.run_id, str(upload.uploaded_by_id))]


def test_stale_runs_are_closed_as_failed_and_the_policy_becomes_ready() -> None:
    from datetime import timedelta  # noqa: PLC0415

    from django.core.management import call_command  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    agent = Agent()
    call_command("expire_stale_drafts", "--minutes", "30")
    assert DraftRun.objects.get().status == "running"  # too young to close
    DraftRun.objects.update(started_at=timezone.now() - timedelta(minutes=45))
    call_command("expire_stale_drafts", "--minutes", "30")
    run = DraftRun.objects.get()
    assert (run.status, run.failure_reason) == ("failed", "timeout")
    assert PolicyUpload.objects.get(pk=agent.upload.pk).status == UploadStatus.READY_FOR_REVIEW
    assert Notification.objects.filter(kind="policy_ready").count() == 1
