"""Internal endpoints for the AI service: the audit of every model call and the monthly usage."""

from datetime import UTC
from typing import Annotated, Literal

from django.db.models import IntegerField, Sum
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, Query, Router, Schema
from pydantic import BaseModel, Field

from .errors import ErrorEnvelope
from .models import AuditEntry
from .service import CommandContext, register_command, run_command
from .service_auth import service_token

router = Router(tags=["internal"])

MODEL_CALL_RECORD = register_command("model_call.record")


class ModelCallIn(Schema):
    task: str = Field(min_length=1, max_length=50)
    provider: str = Field(max_length=50)
    model: str = Field(max_length=100)
    prompt_id: str = Field(min_length=1, max_length=100)
    input_hash: str = Field(min_length=64, max_length=64)
    output_hash: str = Field(default="", max_length=64)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    trace_id: str = Field(min_length=1, max_length=64)
    subject: str = Field(default="", max_length=64)  # e.g. "policy_version:12"; an id, never text
    outcome: Literal["ok", "invalid_output", "budget_exceeded", "error"]


class RecordedOut(BaseModel):
    recorded: bool


class RecordedEnvelope(Schema):
    ok: Literal[True]
    result: RecordedOut


@router.post(
    "/internal/model-calls",
    response={200: RecordedEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=service_token,
    include_in_schema=False,
)
def record_model_call(
    request: HttpRequest,
    payload: ModelCallIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RecordedOut:
        # Hashes, ids and counts only: the audit never holds prompt or completion text.
        ctx.audit(
            target_type="model_call",
            target_id=payload.trace_id,
            before=None,
            after={
                **payload.model_dump(),
                "total_tokens": payload.input_tokens + payload.output_tokens,
            },
        )
        return RecordedOut(recorded=True)

    return run_command(
        request, MODEL_CALL_RECORD, payload.model_dump(), idempotency_key, handle, csrf=False
    )


class UsageQuery(Schema):
    task: str = Field(min_length=1, max_length=50)


class UsageOut(Schema):
    task: str
    month: str  # UTC "YYYY-MM"
    total_tokens: int


@router.get(
    "/internal/model-usage", response={200: UsageOut}, auth=service_token, include_in_schema=False
)
def model_usage(request: HttpRequest, query: Query[UsageQuery]) -> UsageOut:
    """Tokens the audited calls of one task spent in the current UTC month."""
    now = timezone.now().astimezone(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = AuditEntry.objects.filter(
        command=MODEL_CALL_RECORD.name, created_at__gte=start, after__task=query.task
    ).aggregate(
        total=Coalesce(Sum(Cast(KeyTextTransform("total_tokens", "after"), IntegerField())), 0)
    )["total"]
    return UsageOut(task=query.task, month=start.strftime("%Y-%m"), total_tokens=int(total))
