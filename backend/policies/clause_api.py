from typing import Annotated, Any, Literal

from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, Router, Schema

from accounts.models import ROLE_ADMIN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, InUseDetails, validation_error
from commands.service import CommandContext, register_command, run_command

from . import clauses as logic
from .common import UploadOut, _parse_id, _upload_out
from .models import (
    AttemptStatus,
    Clause,
    DraftedItem,
    GuidanceText,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
    VersionStatus,
)

router = Router()
_admin = require_role(ROLE_ADMIN)

CLAUSE_SPLIT = register_command("clause.split")
CLAUSE_MERGE = register_command("clause.merge")


class LinkedItem(Schema):
    kind: Literal["rule", "question", "guidance"]
    id: str


class ClauseOut(Schema):
    id: str
    label: str
    page: int
    char_start: int
    char_end: int
    text: str
    link_count: int
    linked: list[LinkedItem]
    guidance: bool
    guidance_drafted: bool = False


class SourceOut(Schema):
    upload: UploadOut
    document_id: str
    editable: bool
    clauses: list[ClauseOut]


class SourceEnvelope(Schema):
    ok: Literal[True]
    result: SourceOut


class SplitIn(Schema):
    offset: int  # character index in the stored text where the second clause starts


def _text(attempt: UploadAttempt) -> str:
    with attempt.text_file.open("rb") as handle:
        return str(handle.read().decode("utf-8"))


def _ready_attempt(upload: PolicyUpload) -> UploadAttempt:
    if upload.status != UploadStatus.READY_FOR_REVIEW:
        raise Http404
    attempt = upload.attempts.filter(status=AttemptStatus.SUCCEEDED).order_by("-number").first()
    if attempt is None or not attempt.text_file:
        raise Http404
    result: UploadAttempt = attempt
    return result


def _ensure_clauses(attempt: UploadAttempt, text: str) -> None:
    """Create the clauses once; later opens read what is stored."""
    if Clause.objects.filter(attempt=attempt).exists():
        return
    locked = UploadAttempt.objects.select_for_update().get(pk=attempt.pk)
    if Clause.objects.filter(attempt=locked).exists():
        return
    spans = logic.initial_spans(text)
    Clause.objects.bulk_create(
        [
            Clause(attempt=locked, label=i + 1, char_start=s.start, char_end=s.end)
            for i, s in enumerate(spans)
        ]
    )
    locked.next_clause_label = len(spans) + 1
    locked.save(update_fields=["next_clause_label"])


def _links(version: PolicyVersion, upload: PolicyUpload) -> list[logic.Link]:
    """Everything that cites the document: Rules, Questions and kept Guidance Text."""
    kept = [
        logic.Link("guidance", str(g.pk), g.char_start, g.char_end)
        for g in GuidanceText.objects.filter(version=version, document_id=str(upload.pk))
    ]
    return [*logic.links_in(version.rule_set, upload.pk), *kept]


def _build(
    upload: PolicyUpload, attempt: UploadAttempt, version: PolicyVersion, text: str
) -> SourceOut:
    links = _links(version, upload)
    ai_guidance = set(
        DraftedItem.objects.filter(version=version, kind="guidance").values_list(
            "item_id", flat=True
        )
    )
    out: list[ClauseOut] = []
    for clause in Clause.objects.filter(attempt=attempt).order_by("char_start"):
        mine = logic.links_to(links, clause.char_start, clause.char_end)
        out.append(
            ClauseOut(
                id=str(clause.pk),
                label=f"C{clause.label}",
                page=logic.page_of(attempt.page_offsets, clause.char_start),
                char_start=clause.char_start,
                char_end=clause.char_end,
                text=text[clause.char_start : clause.char_end],
                link_count=len(mine),
                guidance=any(x.kind == "guidance" for x in mine),
                guidance_drafted=any(x.kind == "guidance" and x.id in ai_guidance for x in mine),
                linked=[LinkedItem(kind=x.kind, id=x.id) for x in mine],  # type: ignore[arg-type]
            )
        )
    return SourceOut(
        upload=_upload_out(upload),
        document_id=str(upload.pk),
        editable=version.status in (VersionStatus.DRAFT, VersionStatus.IN_REVIEW),
        clauses=out,
    )


@router.get(
    "/policy-uploads/{upload_id}/source",
    response={200: SourceEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def get_source(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    with transaction.atomic():
        upload = (
            PolicyUpload.objects.select_related("brand")
            .filter(pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True)
            .first()
        )
        if upload is None:
            raise Http404
        attempt = _ready_attempt(upload)
        version = PolicyVersion.objects.get(upload=upload)
        text = _text(attempt)
        _ensure_clauses(attempt, text)
        return {"ok": True, "result": _build(upload, attempt, version, text)}


def _in_use(found: list[logic.Link]) -> CommandError:
    things = logic.things(found)
    return CommandError(
        ErrorCode.IN_USE,
        f"In use by {len(found)} {things}",
        InUseDetails(count=len(found), things=things),
    )


def _locked(upload_id: str) -> tuple[PolicyUpload, UploadAttempt, PolicyVersion, str]:
    upload = (
        PolicyUpload.objects.select_related("brand")
        .filter(pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True)
        .first()
    )
    if upload is None or upload.status != UploadStatus.READY_FOR_REVIEW:
        raise validation_error("Upload has no source text")
    # The version row is the mutex shared with rule editing, so a link cannot appear mid-edit.
    version = PolicyVersion.objects.select_for_update().get(upload=upload)
    try:
        attempt = _ready_attempt(upload)
    except Http404:
        raise validation_error("Upload has no source text") from None
    text = _text(attempt)
    _ensure_clauses(attempt, text)
    return upload, attempt, version, text


def _require_editable(version: PolicyVersion) -> None:
    if version.status not in (VersionStatus.DRAFT, VersionStatus.IN_REVIEW):
        raise validation_error("Only a draft or a version in review can be edited")


def _clause(attempt: UploadAttempt, clause_id: str) -> Clause:
    clause = Clause.objects.filter(attempt=attempt, pk=_parse_id(clause_id, "Clause")).first()
    if clause is None:
        raise validation_error("Clause does not exist")
    found: Clause = clause
    return found


def _span_dict(clause: Clause) -> dict[str, Any]:
    return {
        "id": clause.pk,
        "label": clause.label,
        "start": clause.char_start,
        "end": clause.char_end,
    }


@router.post(
    "/policy-uploads/{upload_id}/clauses/{clause_id}/split",
    response={200: SourceEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def split_clause(
    request: HttpRequest,
    upload_id: str,
    clause_id: str,
    payload: SplitIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> SourceOut:
        upload, attempt, version, text = _locked(upload_id)
        _require_editable(version)
        clause = _clause(attempt, clause_id)
        found = logic.links_to(_links(version, upload), clause.char_start, clause.char_end)
        if found:
            raise _in_use(found)
        offset = payload.offset
        if not clause.char_start < offset < clause.char_end:
            raise validation_error("Cannot split at the start or end of a clause", "offset")
        first = logic.trimmed(text, clause.char_start, offset)
        second = logic.trimmed(text, offset, clause.char_end)
        if first is None or second is None:
            raise validation_error("Cannot split inside whitespace only", "offset")
        locked = UploadAttempt.objects.select_for_update().get(pk=attempt.pk)
        before = _span_dict(clause)
        clause.char_start, clause.char_end = first.start, first.end
        clause.save(update_fields=["char_start", "char_end"])
        added = Clause.objects.create(
            attempt=locked,
            label=locked.next_clause_label,
            char_start=second.start,
            char_end=second.end,
        )
        locked.next_clause_label += 1
        locked.save(update_fields=["next_clause_label"])
        ctx.audit(
            target_type="clause",
            target_id=str(clause.pk),
            before=before,
            after={"first": _span_dict(clause), "second": _span_dict(added)},
        )
        return _build(upload, attempt, version, text)

    body = {"upload_id": upload_id, "clause_id": clause_id, "offset": payload.offset}
    return run_command(request, CLAUSE_SPLIT, body, idempotency_key, handle)


@router.post(
    "/policy-uploads/{upload_id}/clauses/{clause_id}/merge-next",
    response={200: SourceEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def merge_with_next(
    request: HttpRequest,
    upload_id: str,
    clause_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> SourceOut:
        upload, attempt, version, text = _locked(upload_id)
        _require_editable(version)
        clause = _clause(attempt, clause_id)
        following = (
            Clause.objects.filter(attempt=attempt, char_start__gt=clause.char_start)
            .order_by("char_start")
            .first()
        )
        if following is None:
            raise validation_error("There is no next clause to merge with")
        links = _links(version, upload)
        found = logic.links_to(links, clause.char_start, clause.char_end) + logic.links_to(
            links, following.char_start, following.char_end
        )
        if found:
            raise _in_use(found)
        before = {"first": _span_dict(clause), "second": _span_dict(following)}
        clause.char_end = following.char_end
        following.delete()
        clause.save(update_fields=["char_end"])
        ctx.audit(
            target_type="clause", target_id=str(clause.pk), before=before, after=_span_dict(clause)
        )
        return _build(upload, attempt, version, text)

    body = {"upload_id": upload_id, "clause_id": clause_id}
    return run_command(request, CLAUSE_MERGE, body, idempotency_key, handle)
