import json
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.db import connection, connections, transaction
from django.test import Client, RequestFactory

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from catalog.api import BRAND_CREATE
from catalog.models import BatteryType, Brand, Category
from catalog.references import brand_references
from commands.errors import CommandError, ErrorCode
from commands.models import AuditEntry, IdempotencyRecord
from commands.references import ReferenceCheck
from commands.service import CommandContext, registered_commands, run_command

pytestmark = pytest.mark.django_db

PASSWORD = "correct-horse-battery"


def _client(role: str) -> Client:
    user = User.objects.create_user(username=f"u-{role}", password=PASSWORD, role=role)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def admin() -> Client:
    return _client(ROLE_ADMIN)


@pytest.fixture
def technician() -> Client:
    return _client(ROLE_TECHNICIAN)


def _post(client: Client, name: str, key: str | None = "k1") -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post(
        "/api/brands", {"name": name}, content_type="application/json", headers=headers
    )


def _patch(client: Client, brand_id: object, name: str, key: str | None = "k1") -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.patch(
        f"/api/brands/{brand_id}", {"name": name}, content_type="application/json", headers=headers
    )


def _delete(client: Client, brand_id: object, key: str | None = "k1") -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.delete(f"/api/brands/{brand_id}", headers=headers)


@pytest.fixture
def references(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[ReferenceCheck]]:
    checks: list[ReferenceCheck] = []
    monkeypatch.setattr(brand_references, "_checks", checks)
    yield checks


def test_no_session_is_401() -> None:
    client = Client()
    assert _post(client, "Yuasa").status_code == 401
    assert _patch(client, 1, "Yuasa").status_code == 401
    assert _delete(client, 1).status_code == 401
    assert client.get("/api/brands").status_code == 401
    assert Brand.objects.count() == 0


def test_technician_writes_are_forbidden_and_leave_nothing(technician: Client) -> None:
    brand = Brand.objects.create(name="Yuasa")
    for response in (
        _post(technician, "Exide"),
        _patch(technician, brand.pk, "X"),
        _delete(technician, brand.pk),
    ):
        assert response.status_code == 403
        assert response.json()["ok"] is False
        assert response.json()["error"]["code"] == "ForbiddenPrincipal"
    assert list(Brand.objects.values_list("name", flat=True)) == ["Yuasa"]
    assert Brand.objects.get().deleted_at is None
    assert AuditEntry.objects.count() == 0
    assert IdempotencyRecord.objects.count() == 0


def test_missing_key_is_validation(admin: Client) -> None:
    response = _post(admin, "Yuasa", key=None)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "Validation"
    assert Brand.objects.count() == 0


def test_create_trims_lists_first_and_audits(admin: Client) -> None:
    _post(admin, "Exide", key="a")
    response = _post(admin, "  Yuasa ", key="b")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["result"]["name"] == "Yuasa"
    assert body["result"]["created_at"]
    names = [b["name"] for b in admin.get("/api/brands").json()["result"]]
    assert names == ["Yuasa", "Exide"]
    audit = AuditEntry.objects.get(target_id=body["result"]["id"])
    user = User.objects.get()
    assert (audit.principal_kind, audit.principal_id, audit.on_behalf_of) == (
        "user",
        str(user.pk),
        "",
    )
    assert audit.command == "brand.create"
    assert audit.target_type == "brand"
    assert audit.before is None
    assert audit.after == {"name": "Yuasa"}
    assert audit.idempotency_key == "b"
    assert audit.created_at.utcoffset().total_seconds() == 0


def test_replay_returns_stored_response_without_second_effect(admin: Client) -> None:
    first = _post(admin, "Yuasa")
    second = _post(admin, "Yuasa")
    assert second.status_code == first.status_code == 200
    assert second.json() == first.json()
    assert Brand.objects.count() == 1
    assert AuditEntry.objects.count() == 1
    assert IdempotencyRecord.objects.count() == 1


def test_key_reuse_with_different_payload_is_duplicate(admin: Client) -> None:
    _post(admin, "Yuasa")
    response = _post(admin, "Exide")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "Duplicate"
    assert Brand.objects.count() == 1
    assert AuditEntry.objects.count() == 1


def test_same_key_is_scoped_per_command(admin: Client) -> None:
    created = _post(admin, "Yuasa", key="shared").json()["result"]["id"]
    assert _patch(admin, created, "Yuasa2", key="shared").status_code == 200


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "yuasa", "YUASA ", "bad\x00name"])
def test_bad_create_name_is_validation_and_unsaved(admin: Client, name: str) -> None:
    Brand.objects.create(name="Yuasa")
    response = _post(admin, name)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "Validation"
    assert [d["field"] for d in error["details"]] == ["name"]
    assert error["details"][0]["message"]
    assert Brand.objects.count() == 1
    assert AuditEntry.objects.count() == 0
    assert IdempotencyRecord.objects.count() == 0


def test_hundred_character_name_is_valid(admin: Client) -> None:
    assert _post(admin, "x" * 100).status_code == 200


def test_missing_body_field_uses_the_envelope(admin: Client) -> None:
    response = admin.post(
        "/api/brands", {}, content_type="application/json", headers={"Idempotency-Key": "k"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "Validation"
    assert body["error"]["details"][0]["field"] == "name"


@pytest.mark.django_db(transaction=True)
def test_concurrent_identical_requests_create_one_row() -> None:
    admin_user = User.objects.create_user(username="u-admin", password=PASSWORD, role=ROLE_ADMIN)
    barrier = threading.Barrier(2)
    responses: list[Any] = []

    def worker() -> None:
        try:
            client = Client()
            client.force_login(admin_user)
            barrier.wait()
            responses.append(_post(client, "Yuasa", key="race"))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    assert Brand.objects.count() == 1
    assert AuditEntry.objects.count() == 1
    assert IdempotencyRecord.objects.count() == 1


def test_edit_persists_and_audits_before_and_after(admin: Client) -> None:
    brand = Brand.objects.create(name="Yuasa")
    response = _patch(admin, brand.pk, " Exide ")
    assert response.status_code == 200
    brand.refresh_from_db()
    assert brand.name == "Exide"
    audit = AuditEntry.objects.get(command="brand.update")
    assert audit.before == {"name": "Yuasa"}
    assert audit.after == {"name": "Exide"}


def test_edit_to_own_name_in_other_case_is_allowed(admin: Client) -> None:
    brand = Brand.objects.create(name="Yuasa")
    assert _patch(admin, brand.pk, "YUASA").status_code == 200


@pytest.mark.parametrize("name", ["", "exide", "x" * 101])
def test_bad_edit_name_is_validation_and_unsaved(admin: Client, name: str) -> None:
    brand = Brand.objects.create(name="Yuasa")
    Brand.objects.create(name="Exide")
    response = _patch(admin, brand.pk, name)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "Validation"
    assert error["details"][0]["field"] == "name"
    brand.refresh_from_db()
    assert brand.name == "Yuasa"
    assert AuditEntry.objects.count() == 0


def test_delete_free_brand_is_soft_and_name_reusable(admin: Client) -> None:
    brand = Brand.objects.create(name="Yuasa")
    response = _delete(admin, brand.pk)
    assert response.status_code == 200
    brand.refresh_from_db()
    assert brand.deleted_at is not None
    assert admin.get("/api/brands").json()["result"] == []
    audit = AuditEntry.objects.get(command="brand.delete")
    assert audit.before == {"name": "Yuasa", "deleted_at": None}
    assert audit.after is not None and audit.after["deleted_at"]
    assert _post(admin, "yuasa", key="again").status_code == 200
    assert Brand.objects.count() == 2


def test_delete_in_use_is_blocked_with_count(
    admin: Client, references: list[ReferenceCheck]
) -> None:
    brand = Brand.objects.create(name="Yuasa")
    references.append(
        ReferenceCheck("battery types", lambda brand_id: 3 if brand_id == brand.pk else 0)
    )
    response = _delete(admin, brand.pk)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "InUse"
    assert error["details"] == {"count": 3, "things": "battery types"}
    assert error["message"] == "In use by 3 battery types"
    brand.refresh_from_db()
    assert brand.deleted_at is None
    assert AuditEntry.objects.count() == 0
    listed = admin.get("/api/brands").json()["result"]
    assert [(b["name"], b["in_use_count"]) for b in listed] == [("Yuasa", 3)]


def test_list_open_to_technician_with_zero_in_use(technician: Client) -> None:
    Brand.objects.create(name="Yuasa")
    Brand.objects.create(name="Gone", deleted_at="2026-01-01T00:00:00Z")
    result = technician.get("/api/brands").json()["result"]
    assert [(b["name"], b["in_use_count"]) for b in result] == [("Yuasa", 0)]


@pytest.mark.parametrize("target", ["999999", "abc"])
def test_unknown_target_is_validation(admin: Client, target: str) -> None:
    for response in (_patch(admin, target, "X"), _delete(admin, target)):
        assert response.status_code == 422
        assert response.json()["error"]["details"] == [
            {"field": None, "message": "Brand does not exist"}
        ]


def test_deleted_target_is_not_revived(admin: Client) -> None:
    brand = Brand.objects.create(name="Yuasa")
    _delete(admin, brand.pk, key="d1")
    audits = AuditEntry.objects.count()
    for response in (_patch(admin, brand.pk, "New", key="e1"), _delete(admin, brand.pk, key="d2")):
        assert response.status_code == 422
        assert response.json()["error"]["details"][0]["message"] == "Brand does not exist"
    brand.refresh_from_db()
    assert brand.deleted_at is not None and brand.name == "Yuasa"
    assert AuditEntry.objects.count() == audits


def test_failing_command_after_audit_leaves_no_audit_or_key(admin: Client) -> None:
    user = User.objects.get()
    rf_request = RequestFactory().post("/x")
    rf_request.auth = user
    rf_request._dont_enforce_csrf_checks = True

    def handler(ctx: CommandContext) -> Any:
        ctx.audit(target_type="brand", target_id="1", before=None, after={"name": "X"})
        raise CommandError(ErrorCode.TRANSIENT, "boom")

    response = run_command(rf_request, BRAND_CREATE, {"name": "X"}, "rollback-key", handler)
    assert response.status_code == 503
    assert json.loads(response.content)["error"]["code"] == "Transient"
    assert AuditEntry.objects.count() == 0
    assert IdempotencyRecord.objects.count() == 0


def test_audit_rows_cannot_be_changed_through_the_orm(admin: Client) -> None:
    _post(admin, "Yuasa")
    entry = AuditEntry.objects.get()
    entry.command = "tampered"
    with pytest.raises(TypeError):
        entry.save()
    with pytest.raises(TypeError):
        entry.delete()
    with pytest.raises(TypeError):
        AuditEntry.objects.all().update(command="x")
    with pytest.raises(TypeError):
        AuditEntry.objects.all().delete()
    assert AuditEntry.objects.get().command == "brand.create"


# Every registered command must have a replay case here; a new command without one fails the test.
def _existing_brand() -> int:
    return int(Brand.objects.create(name="Existing").pk)


def _existing_type() -> int:
    brand = Brand.objects.create(name="TypeBrand")
    category = Category.objects.create(name="TypeCategory")
    return int(BatteryType.objects.create(name="N40", brand=brand, category=category).pk)


def _brand_and_category() -> tuple[int, int]:
    brand = Brand.objects.create(name="NewTypeBrand")
    return int(brand.pk), int(Category.objects.create(name="NewTypeCategory").pk)


def _create_type_case() -> tuple[str, str, dict[str, Any] | None]:
    brand_id, category_id = _brand_and_category()
    body = {"name": "Replayed", "brand_id": str(brand_id), "category_id": str(category_id)}
    return ("post", "/api/battery-types", body)


REPLAY_CASES: dict[str, Callable[[], tuple[str, str, dict[str, Any] | None]]] = {
    "brand.create": lambda: ("post", "/api/brands", {"name": "Replayed"}),
    "brand.update": lambda: ("patch", f"/api/brands/{_existing_brand()}", {"name": "Renamed"}),
    "brand.delete": lambda: ("delete", f"/api/brands/{_existing_brand()}", None),
    "battery_type.create": _create_type_case,
    "battery_type.update": lambda: (
        "patch",
        f"/api/battery-types/{_existing_type()}",
        {"name": "Renamed"},
    ),
    "battery_type.delete": lambda: ("delete", f"/api/battery-types/{_existing_type()}", None),
}


CUSTOMER_COMMANDS = {  # replays in test_customers.py, test_claims.py and test_claim_photos.py
    "customer.create",
    "customer.update",
    "claim.admit",
    "claim_photo.upload",
    "claim.photo_set",
    "claim.photo_remove",
    "claim.delete",
    "inspection.start",
    "answer.submit",
    "answer.edit",
    "inspection.submit",
    "customer.delete",
    "claim.decide",  # replay in test_escalation_review.py
    "notification.read",  # replay in test_notifications.py
}

AI_COMMANDS = {
    "model_call.record",
    "proposal.propose",
    "proposal.confirm",
    "proposal.reject",
    "draft.propose_fact",
    "draft.propose_question",
    "draft.propose_rule",
    "draft.propose_guidance",
    "draft.flag_ambiguity",
    "draft.finish",
    "draft.again",
    "eval.pipeline_start",
    "eval.pipeline_complete",
}  # token commands; replays live in their own test files (proposals, drafting, evals)

POLICY_COMMANDS = {
    "policy_upload.create",
    "policy_upload.reupload",
    "policy_upload.report_extraction",
    "policy_upload.issue_download_url",
    "clause.split",
    "clause.merge",
    "fact.create",
    "fact.update",
    "fact.delete",
    "rule.create",
    "rule.update",
    "rule.delete",
    "review.mark",
    "review.clear",
    "guidance.keep",
    "guidance.remove",
    "worklist.flag",
    "worklist.resolve",
    "worklist.reopen",
    "finding.acknowledge",
    "policy.save_draft",
    "policy.approve",
    "question.create",
    "question.update",
    "question.delete",
    "question.move",
}


def test_every_registered_command_has_a_replay_case() -> None:
    # Policy commands take multipart or service-token calls; their replays are in test_policies.py.
    assert registered_commands() - POLICY_COMMANDS - CUSTOMER_COMMANDS - AI_COMMANDS == set(
        REPLAY_CASES
    )


@pytest.mark.parametrize("command", sorted(REPLAY_CASES))
def test_every_command_replays_without_a_second_effect(admin: Client, command: str) -> None:
    method, path, body = REPLAY_CASES[command]()
    send = getattr(admin, method)

    def call() -> Any:
        kwargs: dict[str, Any] = {"headers": {"Idempotency-Key": "replay-key"}}
        if body is not None:
            return send(path, body, content_type="application/json", **kwargs)
        return send(path, **kwargs)

    first = call()
    audits = AuditEntry.objects.filter(command=command).count()
    snapshot = (
        list(Brand.objects.order_by("pk").values()),
        list(BatteryType.objects.order_by("pk").values()),
    )
    second = call()
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert audits == 1
    assert AuditEntry.objects.filter(command=command).count() == 1
    assert (
        list(Brand.objects.order_by("pk").values()),
        list(BatteryType.objects.order_by("pk").values()),
    ) == snapshot
    assert IdempotencyRecord.objects.filter(command=command).count() == 1


@pytest.mark.django_db(transaction=True)
def test_app_role_cannot_update_or_delete_audit_rows() -> None:
    """Rebuild the audit table with the runtime role's default privileges, as init.sql does."""
    from django.core.management import call_command
    from django.db.utils import ProgrammingError

    role = "audit_test_app_role"
    with connection.cursor() as cur:
        cur.execute("SELECT current_user")
        owner = cur.fetchone()[0]
        cur.execute(f"DROP ROLE IF EXISTS {role}")
        cur.execute(f"CREATE ROLE {role}")
        cur.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
        cur.execute(
            f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public '
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
        )
        cur.execute(
            f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public '
            f"GRANT USAGE, SELECT ON SEQUENCES TO {role}"
        )
    try:
        call_command("migrate", "commands", "zero", verbosity=0)
        call_command("migrate", "commands", verbosity=0)
        with connection.cursor() as cur:
            cur.execute(f"SET ROLE {role}")
            cur.execute(
                "INSERT INTO commands_auditentry (principal_kind, principal_id, "
                "on_behalf_of, command, "
                "target_type, target_id, created_at, idempotency_key) "
                "VALUES ('user', '1', '', 'c', 't', '1', now(), 'k')"
            )
            cur.execute("SELECT count(*) FROM commands_auditentry")
            assert cur.fetchone() == (1,)
            for sql in (
                "UPDATE commands_auditentry SET command = 'x'",
                "DELETE FROM commands_auditentry",
                "TRUNCATE commands_auditentry",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    with transaction.atomic():
                        cur.execute(sql)
            cur.execute("RESET ROLE")
    finally:
        with connection.cursor() as cur:
            cur.execute("RESET ROLE")
            cur.execute(f"DROP OWNED BY {role}")
            cur.execute(f"DROP ROLE {role}")


def test_openapi_exports_the_closed_error_union() -> None:
    from catalog.api import api

    schema = api.get_openapi_schema()
    codes = set(schema["components"]["schemas"]["ErrorCode"]["enum"])
    assert codes == {
        "Validation", "StaleClaimState", "StaleBase", "PairAlreadyCovered", "NotAskable",
        "InspectionClosed", "InspectionDeleted", "InUse", "ForbiddenPrincipal",
        "IllegalTransition", "Duplicate", "Transient",
    }  # fmt: skip


def _nothing_left() -> None:
    assert AuditEntry.objects.count() == 0
    assert IdempotencyRecord.objects.count() == 0


def test_csrf_failure_uses_the_envelope_and_writes_nothing() -> None:
    user = User.objects.create_user(username="u-csrf", password=PASSWORD, role=ROLE_ADMIN)
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    brand = Brand.objects.create(name="Yuasa")
    headers = {"Idempotency-Key": "csrf"}
    responses = [
        client.post("/api/brands", {"name": "X"}, content_type="application/json", headers=headers),
        client.patch(
            f"/api/brands/{brand.pk}",
            {"name": "X"},
            content_type="application/json",
            headers=headers,
        ),
        client.delete(f"/api/brands/{brand.pk}", headers=headers),
    ]
    for response in responses:
        assert response.status_code == 403
        assert response.json() == {
            "ok": False,
            "error": {
                "code": "ForbiddenPrincipal",
                "message": "CSRF check failed",
                "details": None,
            },
        }
    assert list(Brand.objects.values_list("name", "deleted_at")) == [("Yuasa", None)]
    _nothing_left()

    token = client.get("/api/auth/csrf").cookies["csrftoken"].value
    ok = client.post(
        "/api/brands",
        {"name": "X"},
        content_type="application/json",
        headers={**headers, "X-CSRFToken": token},
    )
    assert ok.status_code == 200
    assert ok.json()["result"]["name"] == "X"


@pytest.mark.parametrize("target", ["99999999999999999999", " 1 ", "1_0", "-1", "١"])
def test_malformed_target_ids_are_not_found(admin: Client, target: str) -> None:
    Brand.objects.create(name="Yuasa")
    for response in (_patch(admin, target, "X"), _delete(admin, target)):
        assert response.status_code == 422
        assert response.json()["error"]["details"] == [
            {"field": None, "message": "Brand does not exist"}
        ]
    assert Brand.objects.get().deleted_at is None
    _nothing_left()


def test_operational_error_is_transient_and_leaves_nothing(admin: Client) -> None:
    from django.db import OperationalError

    request = RequestFactory().post("/x")
    request.auth = User.objects.get()
    request._dont_enforce_csrf_checks = True

    def handler(ctx: CommandContext) -> Any:
        ctx.audit(target_type="brand", target_id="1", before=None, after=None)
        raise OperationalError("db gone")

    response = run_command(request, BRAND_CREATE, {"name": "X"}, "op-key", handler)
    assert response.status_code == 503
    assert json.loads(response.content)["error"]["code"] == "Transient"
    _nothing_left()


def test_create_unique_constraint_race_is_validation(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    Brand.objects.create(name="Yuasa")
    monkeypatch.setattr("catalog.api._name_taken", lambda *a, **k: False)
    response = _post(admin, "yuasa")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "name"
    assert Brand.objects.count() == 1
    _nothing_left()


def test_update_unique_constraint_race_is_validation(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    Brand.objects.create(name="Yuasa")
    other = Brand.objects.create(name="Exide")
    monkeypatch.setattr("catalog.api._name_taken", lambda *a, **k: False)
    response = _patch(admin, other.pk, "yuasa")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "name"
    other.refresh_from_db()
    assert other.name == "Exide"
    _nothing_left()


def test_failed_command_retried_with_same_key_reexecutes(admin: Client) -> None:
    conflict = Brand.objects.create(name="Yuasa")
    assert _post(admin, "Yuasa", key="retry").status_code == 422
    conflict.name = "Renamed"
    conflict.save()
    retry = _post(admin, "Yuasa", key="retry")
    assert retry.status_code == 200
    assert retry.json()["result"]["name"] == "Yuasa"
    assert Brand.objects.count() == 2
    assert AuditEntry.objects.count() == 1
