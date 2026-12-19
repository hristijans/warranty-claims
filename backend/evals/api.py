"""The Builder's pipeline endpoints. Token-authenticated; no user, Admin or Technician passes."""

from typing import Annotated, Any, Literal

from django.http import HttpRequest, HttpResponse
from ninja import Header, NinjaAPI, Schema
from pydantic import Field

from commands.errors import ErrorEnvelope
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command
from commands.service_auth import builder_token

from . import pipeline

api = NinjaAPI(urls_namespace="evals", docs_url=None, openapi_url=None)
register_command_error_handlers(api)

PIPELINE_START = register_command("eval.pipeline_start")
PIPELINE_COMPLETE = register_command("eval.pipeline_complete")
_ERRORS: dict[int | tuple[int, ...], Any] = {
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}
_Key = Annotated[str | None, Header(alias="Idempotency-Key")]


class StartIn(Schema):
    policy_id: int
    config: dict[str, Any] = Field(default_factory=dict)
    source_upload_id: int | None = None
    baseline_version_id: int | None = None
    admin_id: int | None = None


class StartOut(Schema):
    eval_run_id: int
    upload_id: int
    run_id: str
    on_behalf_of: str


class StartEnvelope(Schema):
    ok: Literal[True]
    result: StartOut


class CompleteIn(Schema):
    failure: str = Field(default="", max_length=300)


class CompleteOut(Schema):
    status: str
    failure_reason: str


class CompleteEnvelope(Schema):
    ok: Literal[True]
    result: CompleteOut


@api.post(
    "/internal/evals/pipeline-runs",
    response={200: StartEnvelope, **_ERRORS},
    auth=builder_token,
    include_in_schema=False,
)
def start_pipeline(
    request: HttpRequest, payload: StartIn, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> StartOut:
        return StartOut(**pipeline.start(ctx.principal, **payload.model_dump()))

    return run_command(
        request, PIPELINE_START, payload.model_dump(), idempotency_key, handle, csrf=False
    )


@api.post(
    "/internal/evals/pipeline-runs/{eval_run_id}/complete",
    response={200: CompleteEnvelope, **_ERRORS},
    auth=builder_token,
    include_in_schema=False,
)
def complete_pipeline(
    request: HttpRequest, eval_run_id: int, payload: CompleteIn, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> CompleteOut:
        run = pipeline.complete(ctx.principal, eval_run_id, failure=payload.failure)
        return CompleteOut(status=run.status, failure_reason=run.failure_reason)

    body = {"eval_run_id": eval_run_id, **payload.model_dump()}
    return run_command(request, PIPELINE_COMPLETE, body, idempotency_key, handle, csrf=False)
