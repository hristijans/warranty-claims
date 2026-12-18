import datetime
import io
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from PIL import Image

from claims.models import Claim, ClaimPhoto
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _active, _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _image(fmt: str = "PNG", gps: bool = False) -> bytes:
    image = Image.new("RGB", (8, 8), "red")
    out = io.BytesIO()
    if fmt == "JPEG" and gps:
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}
        image.save(out, "JPEG", exif=exif)
    else:
        image.save(out, fmt)
    return out.getvalue()


def _upload(client: Client, data: bytes, name: str = "../evil/battery.png", key: str = "u1") -> Any:
    file = SimpleUploadedFile(name, data, content_type="image/png")
    return client.post("/api/claim-photos", {"file": file}, headers={"Idempotency-Key": key})


def _set(client: Client, claim_id: str, photo_id: str, key: str) -> Any:
    return client.post(
        f"/api/claims/{claim_id}/photo",
        {"photo_id": photo_id},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _claim(ctx: Ctx, customer: Customer, tech: Client) -> tuple[Any, str]:
    brand, kind = _active(ctx)
    result = _admit(tech, _body(brand, kind, customer)).json()["result"]
    return (brand, kind), result["id"]


def test_upload_strips_gps_renames_and_never_exposes_the_path(ctx: Ctx, _storage: None) -> None:
    tech = _tech("t1")
    response = _upload(tech, _image("JPEG", gps=True))
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert result["name"] == "battery.png"
    photo = ClaimPhoto.objects.get()
    assert "evil" not in photo.file.name and photo.file.name.startswith("claim-photos/")
    stored = Image.open(photo.file.open("rb"))
    assert not stored.getexif().get(0x8825)
    assert "claim-photos" not in response.content.decode()
    assert "claim-photos" not in str(AuditEntry.objects.get(command="claim_photo.upload").after)


@pytest.mark.parametrize("data", [b"not an image at all", b"", b"GIF89a" + b"0" * 30])
def test_upload_rejects_non_images(ctx: Ctx, _storage: None, data: bytes) -> None:
    response = _upload(_tech("t1"), data or b"x")
    assert response.status_code == 422 and ClaimPhoto.objects.count() == 0


def test_upload_rejects_too_large_and_other_roles(ctx: Ctx, _storage: None) -> None:
    assert _upload(_tech("t1"), b"0" * (10 * 1024 * 1024 + 1)).status_code == 422
    assert _upload(ctx.client, _image()).status_code == 403
    assert _upload(Client(), _image()).status_code == 401
    assert ClaimPhoto.objects.count() == 0


def test_upload_replay_stores_one_file(ctx: Ctx, _storage: None) -> None:
    tech = _tech("t1")
    data = _image()
    assert _upload(tech, data).json() == _upload(tech, data).json()
    assert ClaimPhoto.objects.count() == 1
    assert AuditEntry.objects.filter(command="claim_photo.upload").count() == 1


def test_admit_with_photo_attaches_it_in_one_audit_row(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    brand, kind = _active(ctx)
    photo = _upload(tech, _image()).json()["result"]
    response = _admit(tech, _body(brand, kind, customer, photo_id=photo["id"]))
    assert response.status_code == 200, response.content
    assert response.json()["result"]["photo"]["id"] == photo["id"]
    assert ClaimPhoto.objects.get().claim_id == Claim.objects.get().pk
    entry = AuditEntry.objects.get(command="claim.admit")
    assert entry.after["has_photo"] is True and entry.after["photo_id"] == photo["id"]
    assert "battery.png" not in str(entry.after)


def test_admit_rejects_someone_elses_or_used_photo(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    brand, kind = _active(ctx)
    other = _upload(_tech("t2"), _image()).json()["result"]["id"]
    assert _admit(_tech("t1"), _body(brand, kind, customer, photo_id=other)).status_code == 422
    assert Claim.objects.count() == 0


def test_add_replace_remove_with_audit_and_status_lock(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    first = _upload(tech, _image(), key="u1").json()["result"]["id"]
    assert _set(tech, claim_id, first, "s1").json()["result"]["photo"]["id"] == first
    second = _upload(tech, _image("JPEG"), key="u2").json()["result"]["id"]
    assert _set(tech, claim_id, second, "s2").json()["result"]["photo"]["id"] == second
    old = ClaimPhoto.objects.get(pk=first)
    assert old.detached_at is not None
    audit = AuditEntry.objects.filter(command="claim.photo_set").order_by("id").last()
    assert (
        audit is not None
        and audit.before == {"photo_ids": [first]}
        and audit.after == {"photo_ids": [second]}
    )
    removed = tech.delete(f"/api/claims/{claim_id}/photo", headers={"Idempotency-Key": "r1"})
    assert removed.json()["result"]["photo"] is None
    assert (
        tech.delete(f"/api/claims/{claim_id}/photo", headers={"Idempotency-Key": "r2"}).status_code
        == 422
    )

    third = _upload(tech, _image(), key="u3").json()["result"]["id"]
    Claim.objects.filter(pk=claim_id).update(status="awaiting_admin_decision")
    locked = _set(tech, claim_id, third, "s3")
    assert (
        locked.status_code == 422
        and "awaiting an admin decision" in locked.json()["error"]["message"]
    )
    Claim.objects.filter(pk=claim_id).update(status="decided")
    assert (
        tech.delete(f"/api/claims/{claim_id}/photo", headers={"Idempotency-Key": "r3"}).status_code
        == 422
    )


def test_photo_commands_replay_and_non_owner(ctx: Ctx, customer: Customer, _storage: None) -> None:
    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    photo = _upload(tech, _image()).json()["result"]["id"]
    assert _set(tech, claim_id, photo, "same").json() == _set(tech, claim_id, photo, "same").json()
    assert AuditEntry.objects.filter(command="claim.photo_set").count() == 1
    assert (
        tech.delete(f"/api/claims/{claim_id}/photo", headers={"Idempotency-Key": "d"}).status_code
        == 200
    )
    assert (
        tech.delete(f"/api/claims/{claim_id}/photo", headers={"Idempotency-Key": "d"}).status_code
        == 200
    )
    assert AuditEntry.objects.filter(command="claim.photo_remove").count() == 1
    stranger = _tech("t2")
    mine = _upload(stranger, _image(), key="x").json()["result"]["id"]
    assert _set(stranger, claim_id, mine, "n1").status_code == 403


def test_download_is_time_limited_and_owner_only(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    photo = _upload(tech, _image()).json()["result"]["id"]
    _set(tech, claim_id, photo, "s1")
    url = tech.get(f"/api/claim-photos/{photo}/url").json()["result"]["url"]
    got = tech.get(url)
    assert got.status_code == 200 and got["Content-Type"] == "image/png"
    assert b"".join(got.streaming_content)[:4] == b"\x89PNG"
    assert Client().get(url).status_code == 401
    stranger = _tech("t2")
    assert stranger.get(url).status_code == 403
    assert stranger.get(f"/api/claim-photos/{photo}/url").status_code == 403
    assert ctx.client.get(url).status_code == 200  # an Admin may read it (Story 7.3)
    assert tech.get("/api/claim-photos/file/garbage").status_code == 404
    claim = tech.get(f"/api/claims/{claim_id}").content.decode()
    assert "claim-photos/" not in claim


def test_cleanup_removes_orphans_and_detached_after_a_day(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    kept = _upload(tech, _image(), key="a").json()["result"]["id"]
    _set(tech, claim_id, kept, "s1")
    orphan = _upload(tech, _image(), key="b").json()["result"]["id"]
    fresh = _upload(tech, _image(), key="c").json()["result"]["id"]
    old = timezone.now() - datetime.timedelta(hours=25)
    ClaimPhoto.objects.filter(pk=orphan).update(created_at=old)
    replaced = _upload(tech, _image(), key="d").json()["result"]["id"]
    _set(tech, claim_id, replaced, "s2")
    ClaimPhoto.objects.filter(pk=kept).update(detached_at=old)
    path = ClaimPhoto.objects.get(pk=orphan).file.path
    call_command("cleanup_claim_photos")
    assert set(ClaimPhoto.objects.values_list("pk", flat=True)) == {int(fresh), int(replaced)}
    import os

    assert not os.path.exists(path)


def test_expired_or_tampered_token_is_refused(
    ctx: Ctx, customer: Customer, _storage: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claims import photos

    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    photo = _upload(tech, _image()).json()["result"]["id"]
    _set(tech, claim_id, photo, "s1")
    url = tech.get(f"/api/claim-photos/{photo}/url").json()["result"]["url"]
    assert tech.get(url[:-2] + "xx").status_code == 404
    monkeypatch.setattr(photos, "URL_MAX_AGE_SECONDS", -1)
    assert tech.get(url).status_code == 404


def test_deleted_claim_photo_is_not_served_and_is_cleaned_up(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    _, claim_id = _claim(ctx, customer, tech)
    photo = _upload(tech, _image()).json()["result"]["id"]
    _set(tech, claim_id, photo, "s1")
    url = tech.get(f"/api/claim-photos/{photo}/url").json()["result"]["url"]
    tech.delete(f"/api/claims/{claim_id}", headers={"Idempotency-Key": "del"})
    assert tech.get(f"/api/claim-photos/{photo}/url").status_code == 404
    assert tech.get(url).status_code == 404
    assert ClaimPhoto.objects.get(pk=photo).detached_at is not None


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "WEBP"])
def test_real_images_of_other_formats_are_rejected(ctx: Ctx, _storage: None, fmt: str) -> None:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(out, fmt)
    assert _upload(_tech("t1"), out.getvalue()).status_code == 422
    assert ClaimPhoto.objects.count() == 0
