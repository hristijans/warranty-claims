import re
from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from engine import RuleSet, validate_rule_set
from policies.models import PolicyVersion, VersionStatus
from tests.test_clauses import (  # noqa: F401  (fixtures)
    TEXT,
    _make_upload,
    _post,
    _source,
    _storage,
    admin,
    technician,
)

pytestmark = pytest.mark.django_db
# The imported fixtures are used by name; ruff sees the parameters as redefinitions.
# ruff: noqa: F811

NUMBER = {
    "name": "Voltage",
    "type": "number",
    "unit": "V",
    "valid_range": {"lower": "0", "upper": "15", "lower_closed": True, "upper_closed": True},
}
CHOICE = {"name": "Terminal", "type": "choice", "options": ["Clean", "Corroded"]}
BOOL = {"name": "Seal intact", "type": "boolean"}


_ITEM = re.compile(r"^(/api/policy-uploads/\d+)/(facts|rules|questions)/([^/]+)(/move)?$")


def _current_hash(client: Client, path: str) -> str | None:
    match = _ITEM.match(path)
    if match is None:
        return None
    got = client.get(f"{match.group(1)}/rule-set")
    if got.status_code != 200:
        return None
    items = got.json()["result"][match.group(2)]
    return next((i["content_hash"] for i in items if i["id"] == match.group(3)), None)


def _send(
    client: Client,
    method: str,
    path: str,
    body: Any = None,
    key: str = "k",
    expected: str | None = None,
) -> Any:
    """Edits of an existing item carry its current hash unless `expected` overrides it."""
    if method in ("put", "delete") or path.endswith("/move"):
        expected = expected or _current_hash(client, path)
    if expected is not None:
        if method == "delete":
            path = f"{path}?expected_hash={expected}"
        else:
            body = {**body, "expected_hash": expected}
    return (
        getattr(client, method)(
            path, body, content_type="application/json", HTTP_IDEMPOTENCY_KEY=key
        )
        if body is not None
        else getattr(client, method)(
            path, HTTP_IDEMPOTENCY_KEY=key, content_type="application/json"
        )
    )


class Ctx:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.upload = _make_upload()
        self.base = f"/api/policy-uploads/{self.upload.pk}"
        self.clauses = _source(client, self.upload).json()["result"]["clauses"]
        self.n = 0

    def key(self) -> str:
        self.n += 1
        return f"key-{self.n}"

    def fact(self, body: dict[str, Any]) -> Any:
        return _send(self.client, "post", f"{self.base}/facts", body, self.key())

    def fact_id(self, body: dict[str, Any]) -> str:
        response = self.fact(body)
        assert response.status_code == 200, response.content
        return str(
            [f for f in response.json()["result"]["facts"] if f["name"] == body["name"]][0]["id"]
        )

    def rule(self, condition: dict[str, Any], clause: int = 0, **extra: Any) -> Any:
        body = {
            "condition": condition,
            "outcome": "reject",
            "clause_id": self.clauses[clause]["id"],
            **extra,
        }
        return _send(self.client, "post", f"{self.base}/rules", body, self.key())


def group(*terms: dict[str, Any], kind: str = "and") -> dict[str, Any]:
    return {"kind": kind, "operands": list(terms)}


def rng(
    fact_id: str, lower: str | None, upper: str | None, lc: bool = True, uc: bool = False
) -> dict[str, Any]:
    return {
        "kind": "range",
        "fact_id": fact_id,
        "interval": {
            "lower": lower,
            "upper": upper,
            "lower_closed": lc and lower is not None,
            "upper_closed": uc and upper is not None,
        },
    }


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def test_empty_rule_set_and_fact_crud(ctx: Ctx) -> None:
    got = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]
    assert got["facts"] == [] and got["rules"] == [] and got["editable"] is True
    fid = ctx.fact_id(NUMBER)
    fact = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["facts"][0]
    assert fact["unit"] == "V" and fact["asked"] is False and fact["used_by"] == 0
    update = {**NUMBER, "name": "Pack voltage"}
    response = _send(ctx.client, "put", f"{ctx.base}/facts/{fid}", update, ctx.key())
    assert response.json()["result"]["facts"][0]["name"] == "Pack voltage"
    deleted = _send(ctx.client, "delete", f"{ctx.base}/facts/{fid}", None, ctx.key())
    assert deleted.json()["result"]["facts"] == []
    assert [a.command for a in AuditEntry.objects.order_by("id")] == [
        "fact.create",
        "fact.update",
        "fact.delete",
    ]


@pytest.mark.parametrize(
    "mutation,field",
    [
        ({"name": "   "}, "name"),
        ({"name": "x" * 101}, "name"),
        (
            {
                "valid_range": {
                    "lower": "5",
                    "upper": "5",
                    "lower_closed": True,
                    "upper_closed": True,
                }
            },
            "valid_range",
        ),
        (
            {
                "valid_range": {
                    "lower": "9",
                    "upper": "5",
                    "lower_closed": True,
                    "upper_closed": True,
                }
            },
            None,
        ),
        (
            {
                "valid_range": {
                    "lower": "1",
                    "upper": None,
                    "lower_closed": True,
                    "upper_closed": False,
                }
            },
            "valid_range",
        ),
        ({"valid_range": None}, "valid_range"),
    ],
)
def test_number_fact_validation(ctx: Ctx, mutation: dict[str, Any], field: str | None) -> None:
    response = ctx.fact({**NUMBER, **mutation})
    assert response.status_code == 422, response.content
    if field:
        assert response.json()["error"]["details"][0]["field"] == field
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize(
    "options",
    [["Only"], ["A", "a"], ["A", " "], [str(i) for i in range(51)]],
)
def test_choice_option_rules(ctx: Ctx, options: list[str]) -> None:
    assert ctx.fact({**CHOICE, "options": options}).status_code == 422


def test_fact_names_are_unique_case_insensitively(ctx: Ctx) -> None:
    ctx.fact_id(BOOL)
    response = ctx.fact({**BOOL, "name": "  seal INTACT "})
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "name"


def test_rule_create_resolves_clause_hash_summary_and_audit(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    s = ctx.fact_id(BOOL)
    cond = group(
        rng(v, "12", "12.6", True, False),
        {
            "kind": "not",
            "operand": {
                "kind": "cmp",
                "fact_id": s,
                "op": "eq",
                "value": {"type": "boolean", "value": True},
            },
        },
    )
    response = ctx.rule(cond, clause=1, priority=3)
    assert response.status_code == 200, response.content
    rule = response.json()["result"]["rules"][0]
    clause = ctx.clauses[1]
    assert rule["source_clause"]["char_start"] == clause["char_start"]
    assert rule["clause"] == {"id": clause["id"], "label": clause["label"]}
    assert (
        rule["summary"]
        == "All of: Voltage is at least 12 and below 12.6 V; not (Seal intact is Yes)"
    )
    assert len(rule["content_hash"]) == 64 and rule["priority"] == 3
    entry = AuditEntry.objects.get(command="rule.create")
    assert entry.after["content_hash"] == rule["content_hash"] and entry.before is None
    version = PolicyVersion.objects.get(upload=ctx.upload)
    validate_rule_set(RuleSet.model_validate(version.rule_set))
    # the clause is now linked, so the source viewer blocks editing it
    shown = _source(ctx.client, ctx.upload).json()["result"]["clauses"][1]
    assert shown["link_count"] == 1 and shown["linked"][0]["kind"] == "rule"


def test_rule_update_changes_hash_and_audits_both_sides(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    first = ctx.rule(group(rng(v, "1", "2"))).json()["result"]["rules"][0]
    body = {
        "condition": group(rng(v, "1", "3")),
        "outcome": "repair",
        "clause_id": ctx.clauses[0]["id"],
    }
    changed = _send(ctx.client, "put", f"{ctx.base}/rules/{first['id']}", body, ctx.key()).json()[
        "result"
    ]["rules"][0]
    assert changed["id"] == first["id"] and changed["content_hash"] != first["content_hash"]
    entry = AuditEntry.objects.get(command="rule.update")
    assert (
        entry.before["content_hash"] == first["content_hash"] and entry.after["outcome"] == "repair"
    )
    deleted = _send(ctx.client, "delete", f"{ctx.base}/rules/{first['id']}", None, ctx.key())
    assert deleted.json()["result"]["rules"] == []
    assert AuditEntry.objects.get(command="rule.delete").after is None


@pytest.mark.parametrize(
    "case",
    [
        "no_group",
        "nested",
        "range_outside",
        "range_inverted",
        "unknown_fact",
        "bad_clause",
        "text_fact",
        "wrong_option",
    ],
)
def test_rule_validation_failures_save_nothing(ctx: Ctx, case: str) -> None:
    v = ctx.fact_id(NUMBER)
    t = ctx.fact_id({"name": "Notes", "type": "text"})
    c = ctx.fact_id(CHOICE)
    clause = 0
    if case == "no_group":
        cond = rng(v, "1", "2")
    elif case == "nested":
        cond = group(group(rng(v, "1", "2")))
    elif case == "range_outside":
        cond = group(rng(v, "20", "30"))
    elif case == "range_inverted":
        cond = group(rng(v, "5", "1"))
    elif case == "unknown_fact":
        cond = group(rng("f-nope", "1", "2"))
    elif case == "text_fact":
        cond = group(
            {"kind": "cmp", "fact_id": t, "op": "eq", "value": {"type": "text", "value": "x"}}
        )
    elif case == "wrong_option":
        cond = group({"kind": "one_of", "fact_id": c, "options": ["Nope"]})
    else:
        cond = group(rng(v, "1", "2"))
        clause = 99
    body = {
        "condition": cond,
        "outcome": "reject",
        "clause_id": str(ctx.clauses[0]["id"]) if clause == 0 else "99999",
    }
    response = _send(ctx.client, "post", f"{ctx.base}/rules", body, ctx.key())
    assert response.status_code == 422, (case, response.content)
    assert not AuditEntry.objects.filter(command="rule.create").exists()
    assert PolicyVersion.objects.get(upload=ctx.upload).rule_set["rules"] == []


def test_partly_outside_range_is_accepted(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    assert ctx.rule(group(rng(v, "10", "30"))).status_code == 200


def test_fact_in_use_blocks_type_change_option_removal_narrowing_and_delete(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    c = ctx.fact_id(CHOICE)
    ctx.rule(group(rng(v, "1", "10"), {"kind": "one_of", "fact_id": c, "options": ["Corroded"]}))

    def put(fid: str, body: dict[str, Any]) -> Any:
        return _send(ctx.client, "put", f"{ctx.base}/facts/{fid}", body, ctx.key())

    cases = [
        put(v, {**NUMBER, "type": "boolean", "valid_range": None, "unit": None}),
        put(c, {**CHOICE, "options": ["Clean", "Other"]}),
        put(
            v,
            {
                **NUMBER,
                "valid_range": {
                    "lower": "11",
                    "upper": "15",
                    "lower_closed": True,
                    "upper_closed": True,
                },
            },
        ),
        _send(ctx.client, "delete", f"{ctx.base}/facts/{v}", None, ctx.key()),
    ]
    for response in cases:
        assert response.status_code == 409, response.content
        assert response.json()["error"]["details"] == {"count": 1, "things": "rules and questions"}
    # widening, adding options and renaming stay allowed
    wider = {
        **NUMBER,
        "name": "Volts",
        "valid_range": {"lower": "-5", "upper": "20", "lower_closed": True, "upper_closed": True},
    }
    assert put(v, wider).status_code == 200
    assert put(c, {**CHOICE, "options": ["Clean", "Corroded", "Cracked"]}).status_code == 200


def test_only_a_draft_or_in_review_version_can_be_edited(ctx: Ctx) -> None:
    PolicyVersion.objects.filter(upload=ctx.upload).update(status=VersionStatus.IN_REVIEW)
    assert ctx.fact(BOOL).status_code == 200
    PolicyVersion.objects.filter(upload=ctx.upload).update(status=VersionStatus.APPROVED)
    assert ctx.fact(BOOL).status_code == 422
    assert ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["editable"] is False


def test_replay_creates_nothing_twice(ctx: Ctx) -> None:
    one = _send(ctx.client, "post", f"{ctx.base}/facts", BOOL, "same")
    two = _send(ctx.client, "post", f"{ctx.base}/facts", BOOL, "same")
    assert one.json() == two.json()
    assert len(PolicyVersion.objects.get(upload=ctx.upload).rule_set["facts"]) == 1
    assert AuditEntry.objects.filter(command="fact.create").count() == 1


def test_technician_and_anonymous_are_refused(ctx: Ctx, technician: Client) -> None:
    for client, status in ((technician, 403), (Client(), 401)):
        assert client.get(f"{ctx.base}/rule-set").status_code == status
        assert _send(client, "post", f"{ctx.base}/facts", BOOL, "t").status_code == status
        assert _send(client, "post", f"{ctx.base}/rules", {"x": 1}, "t").status_code == status
    assert PolicyVersion.objects.get(upload=ctx.upload).rule_set.get("facts", []) == []


def test_not_ready_upload_has_no_rule_set(ctx: Ctx) -> None:
    from policies.models import PolicyUpload, UploadStatus

    PolicyUpload.objects.filter(pk=ctx.upload.pk).update(status=UploadStatus.INGESTING)
    assert ctx.client.get(f"{ctx.base}/rule-set").status_code == 404
    assert ctx.fact(BOOL).status_code == 422


@pytest.mark.parametrize(
    "case",
    [
        "empty_group",
        "bad_decimal",
        "equal_open_bounds",
        "other_document",
        "bad_outcome",
        "huge_priority",
    ],
)
def test_more_rule_failures_save_nothing(ctx: Ctx, case: str) -> None:
    from policies.models import AttemptStatus, Clause, UploadAttempt

    v = ctx.fact_id(NUMBER)
    body: dict[str, Any] = {
        "condition": group(rng(v, "1", "2")),
        "outcome": "reject",
        "clause_id": ctx.clauses[0]["id"],
    }
    if case == "empty_group":
        body["condition"] = group()
    elif case == "bad_decimal":
        body["condition"] = group(rng(v, "abc", "2"))
    elif case == "equal_open_bounds":
        body["condition"] = group(rng(v, "5", "5", True, False))
    elif case == "bad_outcome":
        body["outcome"] = "explode"
    elif case == "huge_priority":
        body["priority"] = 10**12
    else:
        other = UploadAttempt.objects.create(
            upload=ctx.upload,
            number=2,
            file_name="b.pdf",
            size=1,
            content_hash="h2",
            status=AttemptStatus.FAILED,
        )
        foreign = Clause.objects.create(attempt=other, label=1, char_start=0, char_end=5)
        body["clause_id"] = str(foreign.pk)
    response = _send(ctx.client, "post", f"{ctx.base}/rules", body, ctx.key())
    assert response.status_code == 422, (case, response.content)
    assert not AuditEntry.objects.filter(command="rule.create").exists()


def test_rule_replay_creates_nothing_twice(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    body = {
        "condition": group(rng(v, "1", "2")),
        "outcome": "reject",
        "clause_id": ctx.clauses[0]["id"],
    }
    one = _send(ctx.client, "post", f"{ctx.base}/rules", body, "rk")
    two = _send(ctx.client, "post", f"{ctx.base}/rules", body, "rk")
    assert one.json() == two.json()
    assert len(PolicyVersion.objects.get(upload=ctx.upload).rule_set["rules"]) == 1
    assert AuditEntry.objects.filter(command="rule.create").count() == 1
    other = _send(ctx.client, "post", f"{ctx.base}/rules", {**body, "priority": 5}, "rk")
    assert other.status_code == 409


def test_every_endpoint_refuses_technician_and_anonymous(ctx: Ctx, technician: Client) -> None:
    ctx.fact_id(BOOL)
    calls = [
        ("get", "rule-set", None),
        ("post", "facts", BOOL),
        ("put", "facts/f-x", BOOL),
        ("delete", "facts/f-x", None),
        ("post", "rules", {"x": 1}),
        ("put", "rules/r-x", {"x": 1}),
        ("delete", "rules/r-x", None),
    ]
    for client, status in ((technician, 403), (Client(), 401)):
        for method, path, body in calls:
            response = _send(client, method, f"{ctx.base}/{path}", body, "z")
            assert response.status_code == status, (method, path)
    assert len(PolicyVersion.objects.get(upload=ctx.upload).rule_set["facts"]) == 1


def test_unit_change_is_blocked_in_use_but_rename_with_wide_term_is_allowed(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    ctx.rule(group(rng(v, "10", "30")))  # partly outside [0,15]: accepted

    def put(body: dict[str, Any]) -> Any:
        return _send(ctx.client, "put", f"{ctx.base}/facts/{v}", body, ctx.key())

    assert put({**NUMBER, "unit": "mV"}).status_code == 409
    assert put({**NUMBER, "name": "Pack voltage"}).status_code == 200


# ---- Story 2.6: questions -------------------------------------------------------------------


def _q(
    ctx: Ctx, fact_id: str, text: str = "What is the voltage?", trigger: Any = None, clause: int = 0
) -> Any:
    body = {
        "text": text,
        "fact_id": fact_id,
        "trigger": trigger,
        "clause_id": ctx.clauses[clause]["id"],
    }
    return _send(ctx.client, "post", f"{ctx.base}/questions", body, ctx.key())


def _cmp_bool(fact_id: str, value: bool = True) -> dict[str, Any]:
    return group(
        {
            "kind": "cmp",
            "fact_id": fact_id,
            "op": "eq",
            "value": {"type": "boolean", "value": value},
        }
    )


def test_question_create_appends_order_derives_answer_type_and_audits(ctx: Ctx) -> None:
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    first = _q(ctx, v, clause=1)
    assert first.status_code == 200, first.content
    second = _q(ctx, s, "Is the seal intact?", trigger=group(rng(v, "12", "13")))
    questions = second.json()["result"]["questions"]
    assert [q["order"] for q in questions] == [1, 2]
    assert [q["answer_type"] for q in questions] == ["numeric", "yes_no"]
    assert questions[0]["unit"] == "V" and questions[0]["valid_range"]["upper"] == "15"
    assert questions[0]["clause"]["label"] == ctx.clauses[1]["label"]
    assert questions[1]["trigger_summary"] == "All of: Voltage is at least 12 and below 13 V"
    facts = second.json()["result"]["facts"]
    assert all(f["asked"] for f in facts)
    entry = AuditEntry.objects.filter(command="question.create").first()
    assert entry is not None and entry.after["content_hash"] == questions[0]["content_hash"]
    version = PolicyVersion.objects.get(upload=ctx.upload)
    validate_rule_set(RuleSet.model_validate(version.rule_set))
    shown = _source(ctx.client, ctx.upload).json()["result"]["clauses"][1]
    assert shown["linked"][0]["kind"] == "question"


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "too_long",
        "no_clause",
        "no_fact",
        "own_fact",
        "cycle",
        "trigger_unknown",
        "trigger_text",
        "duplicate_fact",
    ],
)
def test_question_failures_save_nothing(ctx: Ctx, case: str) -> None:
    a, b = ctx.fact_id(BOOL), ctx.fact_id({"name": "Dented", "type": "boolean"})
    text = ctx.fact_id({"name": "Notes", "type": "text"})
    body = {"text": "Q?", "fact_id": a, "trigger": None, "clause_id": ctx.clauses[0]["id"]}
    if case == "empty":
        body["text"] = "   "
    elif case == "too_long":
        body["text"] = "x" * 301
    elif case == "no_clause":
        body["clause_id"] = "99999"
    elif case == "no_fact":
        body["fact_id"] = "f-nope"
    elif case == "own_fact":
        body["trigger"] = _cmp_bool(a)
    elif case == "trigger_unknown":
        body["trigger"] = _cmp_bool("f-nope")
    elif case == "trigger_text":
        body["trigger"] = group(
            {"kind": "cmp", "fact_id": text, "op": "eq", "value": {"type": "text", "value": "x"}}
        )
    elif case == "duplicate_fact":
        assert _q(ctx, a).status_code == 200
    elif case == "cycle":
        assert _q(ctx, a, trigger=_cmp_bool(b)).status_code == 200
        body.update(fact_id=b, trigger=_cmp_bool(a))
    before = AuditEntry.objects.filter(command="question.create").count()
    response = _send(ctx.client, "post", f"{ctx.base}/questions", body, ctx.key())
    assert response.status_code == 422, (case, response.content)
    assert AuditEntry.objects.filter(command="question.create").count() == before
    message = response.json()["error"]["message"]
    expected = {
        "cycle": "cycle",
        "own_fact": "own fact",
        "trigger_unknown": "fact that exists",
        "duplicate_fact": "already asks",
    }
    if case in expected:
        assert expected[case] in message, message


def test_question_update_keeps_fact_and_order_and_changes_hash(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    first = _q(ctx, v).json()["result"]["questions"][0]
    body = {
        "text": "Voltage now?",
        "trigger": None,
        "clause_id": ctx.clauses[1]["id"],
        "fact_id": "ignored",
    }
    response = _send(ctx.client, "put", f"{ctx.base}/questions/{first['id']}", body, ctx.key())
    changed = response.json()["result"]["questions"][0]
    assert changed["fact_id"] == v and changed["order"] == 1 and changed["text"] == "Voltage now?"
    assert changed["content_hash"] != first["content_hash"]
    entry = AuditEntry.objects.get(command="question.update")
    assert entry.before["text"] == "What is the voltage?" and entry.after["text"] == "Voltage now?"


def test_move_swaps_orders_in_one_audited_command(ctx: Ctx) -> None:
    a, b, c = (ctx.fact_id({"name": n, "type": "boolean"}) for n in "ABC")
    for fid, text in ((a, "QA"), (b, "QB"), (c, "QC")):
        _q(ctx, fid, text)
    ids = {
        q["text"]: q["id"]
        for q in ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["questions"]
    }
    moved = _send(
        ctx.client, "post", f"{ctx.base}/questions/{ids['QC']}/move", {"direction": "up"}, ctx.key()
    )
    questions = moved.json()["result"]["questions"]
    assert [q["text"] for q in questions] == ["QA", "QC", "QB"]
    assert len({q["order"] for q in questions}) == 3
    assert AuditEntry.objects.filter(command="question.move").count() == 1
    top = _send(
        ctx.client, "post", f"{ctx.base}/questions/{ids['QA']}/move", {"direction": "up"}, ctx.key()
    )
    assert top.status_code == 422
    bottom = _send(
        ctx.client,
        "post",
        f"{ctx.base}/questions/{ids['QB']}/move",
        {"direction": "down"},
        ctx.key(),
    )
    assert bottom.status_code == 422


def test_deleting_a_question_other_triggers_depend_on_is_in_use(ctx: Ctx) -> None:
    a, b = ctx.fact_id(BOOL), ctx.fact_id({"name": "Dented", "type": "boolean"})
    first = _q(ctx, a, "QA").json()["result"]["questions"][0]
    _q(ctx, b, "QB", trigger=_cmp_bool(a))
    blocked = _send(ctx.client, "delete", f"{ctx.base}/questions/{first['id']}", None, ctx.key())
    assert blocked.status_code == 409
    assert blocked.json()["error"]["details"] == {"count": 1, "things": "question"}
    # the fact stays protected while a question asks it
    assert _send(ctx.client, "delete", f"{ctx.base}/facts/{a}", None, ctx.key()).status_code == 409
    second = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["questions"][1]
    assert (
        _send(
            ctx.client, "delete", f"{ctx.base}/questions/{second['id']}", None, ctx.key()
        ).status_code
        == 200
    )
    assert (
        _send(
            ctx.client, "delete", f"{ctx.base}/questions/{first['id']}", None, ctx.key()
        ).status_code
        == 200
    )
    assert AuditEntry.objects.filter(command="question.delete").count() == 2


def test_question_replay_and_auth(ctx: Ctx, technician: Client) -> None:
    a = ctx.fact_id(BOOL)
    body = {"text": "Seal?", "fact_id": a, "trigger": None, "clause_id": ctx.clauses[0]["id"]}
    one = _send(ctx.client, "post", f"{ctx.base}/questions", body, "qk")
    two = _send(ctx.client, "post", f"{ctx.base}/questions", body, "qk")
    assert one.json() == two.json()
    assert len(PolicyVersion.objects.get(upload=ctx.upload).rule_set["questions"]) == 1
    assert AuditEntry.objects.filter(command="question.create").count() == 1
    qid = one.json()["result"]["questions"][0]["id"]
    calls = [
        ("post", "questions", body),
        ("put", f"questions/{qid}", {"text": "x", "clause_id": "1"}),
        ("delete", f"questions/{qid}", None),
        ("post", f"questions/{qid}/move", {"direction": "up"}),
    ]
    for client, status in ((technician, 403), (Client(), 401)):
        for method, path, payload in calls:
            assert (
                _send(client, method, f"{ctx.base}/{path}", payload, "z").status_code == status
            ), path
    assert len(PolicyVersion.objects.get(upload=ctx.upload).rule_set["questions"]) == 1


# ---- Story 2.7: range findings --------------------------------------------------------------


def test_range_findings_report_gap_then_overlap_and_write_nothing(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    assert ctx.client.get(f"{ctx.base}/range-findings").json()["result"]["findings"] == []
    assert ctx.rule(group(rng(v, "0", "7", True, True))).status_code == 200
    assert ctx.rule(group(rng(v, "8", "15", True, True))).status_code == 200
    audits = AuditEntry.objects.count()
    versions = list(PolicyVersion.objects.values_list("rule_set", flat=True))
    response = ctx.client.get(f"{ctx.base}/range-findings")
    found = response.json()["result"]["findings"]
    assert [(f["kind"], f["fact_name"], f["unit"]) for f in found] == [("gap", "Voltage", "V")]
    assert found[0]["interval"] == {
        "lower": "7",
        "upper": "8",
        "lower_closed": False,
        "upper_closed": False,
    }
    assert len(found[0]["rules"]) == 2 and "Voltage" in found[0]["rules"][0]["summary"]
    assert AuditEntry.objects.count() == audits
    assert list(PolicyVersion.objects.values_list("rule_set", flat=True)) == versions
    # closing the boundary at 7 and 8 -> now two rules share the point 7.5? widen to overlap
    assert ctx.rule(group(rng(v, "7", "9", True, True))).status_code == 200
    kinds = {
        f["kind"] for f in ctx.client.get(f"{ctx.base}/range-findings").json()["result"]["findings"]
    }
    assert kinds == {"overlap"}


def test_range_findings_need_an_admin(ctx: Ctx, technician: Client) -> None:
    path = f"{ctx.base}/range-findings"
    assert technician.get(path).status_code == 403
    assert Client().get(path).status_code == 401


def test_findings_say_which_facts_were_not_fully_analyzed(ctx: Ctx) -> None:
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    assert ctx.rule(group(rng(v, "0", "7", True, True))).status_code == 200
    assert ctx.rule(group(rng(v, "8", "15", True, True))).status_code == 200
    result = ctx.client.get(f"{ctx.base}/range-findings").json()["result"]
    assert result["not_fully_analyzed"] == [] and len(result["findings"]) == 1
    # The editor only writes flat rules, but the engine accepts any shape: an Or that mixes the
    # numeric Fact with another one cannot be separated, so gaps for it are no longer trusted.
    version = PolicyVersion.objects.get(upload=ctx.upload)
    mixed = {
        "kind": "or",
        "operands": [group(rng(v, "9", "10"), _cmp_bool(s)["operands"][0]), _cmp_bool(s)],
    }
    first = version.rule_set["rules"][0]
    version.rule_set["rules"].append({**first, "id": "r-mixed", "condition": mixed})
    version.save()
    after = ctx.client.get(f"{ctx.base}/range-findings").json()["result"]
    assert after["findings"] == []
    assert after["not_fully_analyzed"] == [{"fact_id": v, "fact_name": "Voltage"}]


# ---- Retro: stale-edit protection ------------------------------------------------------------


def _hash_of(ctx: Ctx, kind: str, item_id: str) -> str:
    items = ctx.client.get(f"{ctx.base}/rule-set").json()["result"][kind]
    return str(next(i["content_hash"] for i in items if i["id"] == item_id))


def _stale(response: Any) -> None:
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "StaleBase"


def test_a_stale_fact_edit_or_delete_is_refused_and_changes_nothing(ctx: Ctx) -> None:
    fid = ctx.fact_id(NUMBER)
    seen = _hash_of(ctx, "facts", fid)
    assert (
        _send(ctx.client, "put", f"{ctx.base}/facts/{fid}", {**NUMBER, "name": "A"}, ctx.key())
    ).status_code == 200
    audits = AuditEntry.objects.count()
    renamed = {**NUMBER, "name": "B"}
    _stale(_send(ctx.client, "put", f"{ctx.base}/facts/{fid}", renamed, ctx.key(), seen))
    _stale(_send(ctx.client, "delete", f"{ctx.base}/facts/{fid}", None, ctx.key(), seen))
    assert AuditEntry.objects.count() == audits
    assert ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["facts"][0]["name"] == "A"


def test_a_stale_rule_edit_or_delete_is_refused(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    rules = ctx.rule(group(rng(v, "0", "7", True, True))).json()["result"]["rules"]
    rid = rules[0]["id"]
    seen = rules[0]["content_hash"]
    body = {
        "condition": group(rng(v, "0", "8", True, True)),
        "outcome": "reject",
        "clause_id": ctx.clauses[0]["id"],
    }
    assert _send(ctx.client, "put", f"{ctx.base}/rules/{rid}", body, ctx.key()).status_code == 200
    _stale(_send(ctx.client, "put", f"{ctx.base}/rules/{rid}", body, ctx.key(), seen))
    _stale(_send(ctx.client, "delete", f"{ctx.base}/rules/{rid}", None, ctx.key(), seen))
    assert len(ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["rules"]) == 1


def test_a_stale_question_edit_delete_or_move_is_refused(ctx: Ctx) -> None:
    a, b = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    _q(ctx, a, "First?")
    questions = _q(ctx, b, "Second?").json()["result"]["questions"]
    first, second = questions[0], questions[1]
    seen = second["content_hash"]
    moved = {"direction": "up"}
    path = f"{ctx.base}/questions/{second['id']}"
    assert _send(ctx.client, "post", f"{path}/move", moved, ctx.key()).status_code == 200
    _stale(_send(ctx.client, "post", f"{path}/move", {"direction": "down"}, ctx.key(), seen))
    edit = {"text": "Changed?", "clause_id": ctx.clauses[0]["id"]}
    _stale(_send(ctx.client, "put", path, edit, ctx.key(), seen))
    _stale(_send(ctx.client, "delete", path, None, ctx.key(), seen))
    now = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["questions"]
    assert [q["id"] for q in now] == [second["id"], first["id"]]


def test_a_missing_expected_hash_is_rejected(ctx: Ctx) -> None:
    fid = ctx.fact_id(NUMBER)
    unguarded = ctx.client.put(
        f"{ctx.base}/facts/{fid}",
        NUMBER,
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k",
    )
    assert unguarded.status_code == 422
    bare = ctx.client.delete(
        f"{ctx.base}/facts/{fid}", content_type="application/json", HTTP_IDEMPOTENCY_KEY="k2"
    )
    assert bare.status_code == 422


def test_rule_set_links_use_the_upload_id_so_they_survive_re_upload(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    rule = ctx.rule(group(rng(v, "0", "7", True, True))).json()["result"]["rules"][0]
    assert rule["source_clause"]["document_id"] == str(ctx.upload.pk)
    source = ctx.client.get(f"{ctx.base}/source").json()["result"]
    assert source["document_id"] == str(ctx.upload.pk)
    assert source["clauses"][0]["link_count"] == 1
