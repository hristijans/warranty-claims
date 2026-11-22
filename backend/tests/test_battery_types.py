import threading
from collections.abc import Iterator
from typing import Any

import pytest
from django.db import connections
from django.test import Client

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from catalog.models import BatteryType, Brand, Category
from catalog.references import battery_type_references
from commands.models import AuditEntry, IdempotencyRecord
from commands.references import ReferenceCheck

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


@pytest.fixture
def brand() -> Brand:
    return Brand.objects.create(name="Yuasa")  # type: ignore[no-any-return]


@pytest.fixture
def category() -> Category:
    return Category.objects.create(name="Battery")  # type: ignore[no-any-return]


@pytest.fixture
def type_references(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[ReferenceCheck]]:
    checks: list[ReferenceCheck] = []
    monkeypatch.setattr(battery_type_references, "_checks", checks)
    yield checks


def _headers(key: str | None) -> dict[str, str]:
    return {"Idempotency-Key": key} if key is not None else {}


def _post(client: Client, name: str, brand_id: object, category_id: object, key: str = "k1") -> Any:
    body = {"name": name, "brand_id": str(brand_id), "category_id": str(category_id)}
    return client.post(
        "/api/battery-types", body, content_type="application/json", headers=_headers(key)
    )


def _patch(client: Client, type_id: object, body: dict[str, Any], key: str = "k1") -> Any:
    return client.patch(
        f"/api/battery-types/{type_id}",
        body,
        content_type="application/json",
        headers=_headers(key),
    )


def _delete(client: Client, type_id: object, key: str = "k1") -> Any:
    return client.delete(f"/api/battery-types/{type_id}", headers=_headers(key))


def _make(brand: Brand, category: Category, name: str = "N40") -> BatteryType:
    return BatteryType.objects.create(  # type: ignore[no-any-return]
        name=name, brand=brand, category=category
    )


def _nothing_left() -> None:
    assert AuditEntry.objects.count() == 0
    assert IdempotencyRecord.objects.count() == 0


def test_no_session_is_401(brand: Brand, category: Category) -> None:
    client = Client()
    assert _post(client, "N40", brand.pk, category.pk).status_code == 401
    assert _patch(client, 1, {"name": "X"}).status_code == 401
    assert _delete(client, 1).status_code == 401
    assert client.get("/api/battery-types").status_code == 401
    assert client.get("/api/categories").status_code == 401
    assert BatteryType.objects.count() == 0


def test_technician_writes_are_forbidden(
    technician: Client, brand: Brand, category: Category
) -> None:
    existing = _make(brand, category)
    for response in (
        _post(technician, "New", brand.pk, category.pk),
        _patch(technician, existing.pk, {"name": "X"}),
        _delete(technician, existing.pk),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ForbiddenPrincipal"
    existing.refresh_from_db()
    assert (existing.name, existing.deleted_at) == ("N40", None)
    assert BatteryType.objects.count() == 1
    _nothing_left()


def test_create_lists_newest_first_and_audits(
    admin: Client, brand: Brand, category: Category
) -> None:
    _post(admin, "N40", brand.pk, category.pk, key="a")
    response = _post(admin, "  N50 ", brand.pk, category.pk, key="b")
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["name"] == "N50"
    assert (result["brand_id"], result["category_id"]) == (str(brand.pk), str(category.pk))
    assert result["created_at"]
    listed = admin.get("/api/battery-types").json()["result"]
    assert [t["name"] for t in listed] == ["N50", "N40"]
    audit = AuditEntry.objects.get(target_id=result["id"])
    assert audit.command == "battery_type.create"
    assert audit.target_type == "battery_type"
    assert audit.before is None
    assert audit.after == {"name": "N50", "brand_id": brand.pk, "category_id": category.pk}
    assert AuditEntry.objects.count() == 2


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "n40", "N40 "])
def test_bad_name_is_validation_and_unsaved(
    admin: Client, brand: Brand, category: Category, name: str
) -> None:
    _make(brand, category)
    response = _post(admin, name, brand.pk, category.pk)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "Validation"
    assert [d["field"] for d in error["details"]] == ["name"]
    assert BatteryType.objects.count() == 1
    _nothing_left()


def test_same_name_allowed_under_other_brand_or_category(
    admin: Client, brand: Brand, category: Category
) -> None:
    _make(brand, category)
    other_brand = Brand.objects.create(name="Exide")
    other_category = Category.objects.create(name="Other")
    assert _post(admin, "N40", other_brand.pk, category.pk, key="a").status_code == 200
    assert _post(admin, "N40", brand.pk, other_category.pk, key="b").status_code == 200


def test_bad_refs_are_validation(admin: Client, brand: Brand, category: Category) -> None:
    gone = Brand.objects.create(name="Gone", deleted_at="2026-01-01T00:00:00Z")
    cases = [
        (gone.pk, category.pk, "brand_id"),
        (999999, category.pk, "brand_id"),
        ("abc", category.pk, "brand_id"),
        (brand.pk, 999999, "category_id"),
        (brand.pk, "99999999999999999999", "category_id"),
    ]
    for brand_id, category_id, field in cases:
        response = _post(admin, "N40", brand_id, category_id)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "Validation"
        assert response.json()["error"]["details"][0]["field"] == field
    assert BatteryType.objects.count() == 0
    _nothing_left()


def test_rename_of_referenced_type_is_allowed(
    admin: Client, brand: Brand, category: Category, type_references: list[ReferenceCheck]
) -> None:
    type_references.append(ReferenceCheck("policies", lambda _id: 2))
    battery_type = _make(brand, category)
    response = _patch(admin, battery_type.pk, {"name": " N50 "})
    assert response.status_code == 200
    battery_type.refresh_from_db()
    assert battery_type.name == "N50"
    audit = AuditEntry.objects.get(command="battery_type.update")
    assert audit.before == {"name": "N40", "brand_id": brand.pk, "category_id": category.pk}
    assert audit.after == {"name": "N50", "brand_id": brand.pk, "category_id": category.pk}


def test_move_of_unreferenced_type_is_allowed(
    admin: Client, brand: Brand, category: Category
) -> None:
    battery_type = _make(brand, category)
    other_brand = Brand.objects.create(name="Exide")
    other_category = Category.objects.create(name="Other")
    response = _patch(
        admin,
        battery_type.pk,
        {"name": "N40", "brand_id": str(other_brand.pk), "category_id": str(other_category.pk)},
    )
    assert response.status_code == 200
    battery_type.refresh_from_db()
    assert (battery_type.brand_id, battery_type.category_id) == (other_brand.pk, other_category.pk)
    audit = AuditEntry.objects.get(command="battery_type.update")
    assert audit.before == {"name": "N40", "brand_id": brand.pk, "category_id": category.pk}
    assert audit.after == {
        "name": "N40",
        "brand_id": other_brand.pk,
        "category_id": other_category.pk,
    }


def test_move_of_referenced_type_is_in_use(
    admin: Client, brand: Brand, category: Category, type_references: list[ReferenceCheck]
) -> None:
    type_references.append(ReferenceCheck("claims", lambda _id: 4))
    battery_type = _make(brand, category)
    other_brand = Brand.objects.create(name="Exide")
    other_category = Category.objects.create(name="Other")
    for body in (
        {"name": "N40", "brand_id": str(other_brand.pk)},
        {"name": "N40", "category_id": str(other_category.pk)},
    ):
        response = _patch(admin, battery_type.pk, body)
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "InUse"
        assert error["details"] == {"count": 4, "things": "claims"}
    battery_type.refresh_from_db()
    assert (battery_type.brand_id, battery_type.category_id) == (brand.pk, category.pk)
    _nothing_left()


def test_update_to_duplicate_or_dead_brand_is_validation(
    admin: Client, brand: Brand, category: Category
) -> None:
    _make(brand, category, "N40")
    other = _make(brand, category, "N50")
    gone = Brand.objects.create(name="Gone", deleted_at="2026-01-01T00:00:00Z")
    assert _patch(admin, other.pk, {"name": "n40"}).status_code == 422
    assert _patch(admin, other.pk, {"name": "N50", "brand_id": str(gone.pk)}).status_code == 422
    assert _patch(admin, other.pk, {"name": ""}).status_code == 422
    other.refresh_from_db()
    assert (other.name, other.brand_id) == ("N50", brand.pk)
    _nothing_left()


def test_update_unique_constraint_race_is_validation(
    admin: Client, brand: Brand, category: Category, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make(brand, category, "N40")
    other = _make(brand, category, "N50")
    monkeypatch.setattr("catalog.api._type_name_taken", lambda *a, **k: False)
    response = _patch(admin, other.pk, {"name": "n40"})
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "name"
    other.refresh_from_db()
    assert other.name == "N50"
    _nothing_left()


def test_update_with_invalid_category_is_validation(
    admin: Client, brand: Brand, category: Category
) -> None:
    battery_type = _make(brand, category)
    for bad in ("999999", "abc"):
        response = _patch(admin, battery_type.pk, {"name": "N40", "category_id": bad})
        assert response.status_code == 422
        assert response.json()["error"]["details"][0]["field"] == "category_id"
    battery_type.refresh_from_db()
    assert battery_type.category_id == category.pk
    _nothing_left()


def test_move_with_name_collision_in_target_is_validation(
    admin: Client, brand: Brand, category: Category
) -> None:
    other_brand = Brand.objects.create(name="Exide")
    other_category = Category.objects.create(name="Other")
    _make(other_brand, category, "N40")
    _make(brand, other_category, "N40")
    moving = _make(brand, category, "N40")
    for body in (
        {"name": "N40", "brand_id": str(other_brand.pk)},
        {"name": "N40", "category_id": str(other_category.pk)},
    ):
        response = _patch(admin, moving.pk, body)
        assert response.status_code == 422
        assert response.json()["error"]["details"][0]["field"] == "name"
    moving.refresh_from_db()
    assert (moving.brand_id, moving.category_id) == (brand.pk, category.pk)
    _nothing_left()


def test_delete_free_type_is_soft_and_name_reusable(
    admin: Client, brand: Brand, category: Category
) -> None:
    battery_type = _make(brand, category)
    response = _delete(admin, battery_type.pk)
    assert response.status_code == 200
    battery_type.refresh_from_db()
    assert battery_type.deleted_at is not None
    assert admin.get("/api/battery-types").json()["result"] == []
    audit = AuditEntry.objects.get(command="battery_type.delete")
    assert audit.before == {"name": "N40", "deleted_at": None}
    assert audit.after is not None and audit.after["deleted_at"]
    assert _post(admin, "n40", brand.pk, category.pk, key="again").status_code == 200


def test_delete_referenced_type_is_in_use(
    admin: Client, brand: Brand, category: Category, type_references: list[ReferenceCheck]
) -> None:
    battery_type = _make(brand, category)
    type_references.append(ReferenceCheck("policies", lambda _id: 3))
    response = _delete(admin, battery_type.pk)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "InUse"
    assert error["details"] == {"count": 3, "things": "policies"}
    battery_type.refresh_from_db()
    assert battery_type.deleted_at is None
    listed = admin.get("/api/battery-types").json()["result"]
    assert [t["in_use_count"] for t in listed] == [3]
    _nothing_left()


@pytest.mark.parametrize("target", ["999999", "abc", "-1", "99999999999999999999"])
def test_unknown_or_deleted_target_is_validation(admin: Client, target: str) -> None:
    for response in (_patch(admin, target, {"name": "X"}), _delete(admin, target)):
        assert response.status_code == 422
        assert response.json()["error"]["details"] == [
            {"field": None, "message": "Battery type does not exist"}
        ]


def test_deleted_type_is_not_revived(admin: Client, brand: Brand, category: Category) -> None:
    battery_type = _make(brand, category)
    _delete(admin, battery_type.pk, key="d1")
    audits = AuditEntry.objects.count()
    assert _patch(admin, battery_type.pk, {"name": "New"}, key="e1").status_code == 422
    assert _delete(admin, battery_type.pk, key="d2").status_code == 422
    battery_type.refresh_from_db()
    assert battery_type.deleted_at is not None and battery_type.name == "N40"
    assert AuditEntry.objects.count() == audits


def test_brand_delete_blocked_by_live_types_then_allowed(
    admin: Client, brand: Brand, category: Category
) -> None:
    first = _make(brand, category, "N40")
    second = _make(brand, category, "N50")
    response = admin.delete(f"/api/brands/{brand.pk}", headers=_headers("b1"))
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "InUse"
    assert error["details"] == {"count": 2, "things": "battery types"}
    listed = admin.get("/api/brands").json()["result"]
    assert [b["in_use_count"] for b in listed] == [2]
    _delete(admin, first.pk, key="t1")
    _delete(admin, second.pk, key="t2")
    assert admin.delete(f"/api/brands/{brand.pk}", headers=_headers("b2")).status_code == 200


def test_lists_are_open_to_technician_and_filter_by_brand(
    technician: Client, brand: Brand, category: Category
) -> None:
    other_brand = Brand.objects.create(name="Exide")
    _make(brand, category, "N40")
    _make(other_brand, category, "E1")
    BatteryType.objects.create(
        name="Gone", brand=brand, category=category, deleted_at="2026-01-01T00:00:00Z"
    )
    Category.objects.create(name="Alpha")
    names = [t["name"] for t in technician.get("/api/battery-types").json()["result"]]
    assert names == ["E1", "N40"]
    filtered = technician.get(f"/api/battery-types?brand_id={brand.pk}").json()["result"]
    assert [t["name"] for t in filtered] == ["N40"]
    assert technician.get("/api/battery-types?brand_id=abc").json()["result"] == []
    categories = technician.get("/api/categories").json()["result"]
    assert [c["name"] for c in categories] == ["Alpha", "Battery"]


def test_replay_and_key_reuse(admin: Client, brand: Brand, category: Category) -> None:
    first = _post(admin, "N40", brand.pk, category.pk)
    second = _post(admin, "N40", brand.pk, category.pk)
    assert first.json() == second.json()
    assert BatteryType.objects.count() == 1
    assert AuditEntry.objects.count() == 1
    clash = _post(admin, "N50", brand.pk, category.pk)
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "Duplicate"


def test_create_unique_constraint_race_is_validation(
    admin: Client, brand: Brand, category: Category, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make(brand, category)
    monkeypatch.setattr("catalog.api._type_name_taken", lambda *a, **k: False)
    response = _post(admin, "n40", brand.pk, category.pk)
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "name"
    assert BatteryType.objects.count() == 1
    _nothing_left()


def test_migration_adds_only_the_battery_type_table() -> None:
    from django.db import connection

    with connection.cursor() as cur:
        columns = {
            c.name
            for c in connection.introspection.get_table_description(cur, "catalog_batterytype")
        }
        tables = {t for t in connection.introspection.table_names() if t.startswith("catalog_")}
    assert columns == {
        "id",
        "name",
        "brand_id",
        "category_id",
        "deleted_at",
        "created_at",
        "updated_at",
    }
    assert tables == {"catalog_category", "catalog_brand", "catalog_batterytype"}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("rounds", range(5))
def test_brand_delete_vs_type_create_race(rounds: int) -> None:
    admin_user = User.objects.create_user(username="u-admin", password=PASSWORD, role=ROLE_ADMIN)
    brand = Brand.objects.create(name="Yuasa")
    category = Category.objects.create(name="Battery")
    barrier = threading.Barrier(2)
    responses: dict[str, Any] = {}

    def create() -> None:
        try:
            client = Client()
            client.force_login(admin_user)
            barrier.wait()
            responses["create"] = _post(client, "N40", brand.pk, category.pk, key="c")
        finally:
            connections.close_all()

    def delete() -> None:
        try:
            client = Client()
            client.force_login(admin_user)
            barrier.wait()
            responses["delete"] = client.delete(f"/api/brands/{brand.pk}", headers=_headers("d"))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=create), threading.Thread(target=delete)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    created = responses["create"].status_code == 200
    deleted = responses["delete"].status_code == 200
    assert created != deleted
    other = responses["delete"] if created else responses["create"]
    assert other.json()["error"]["code"] in {"Validation", "InUse"}
    brand.refresh_from_db()
    live = BatteryType.objects.filter(deleted_at__isnull=True).count()
    assert live == (1 if created else 0)
    assert (brand.deleted_at is not None) == deleted
