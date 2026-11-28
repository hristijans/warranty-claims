"""The one command path: auth'd principal, Idempotency-Key replay, audit in the same transaction."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, OperationalError, transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from ninja.utils import check_csrf
from pydantic import BaseModel

from .errors import CommandError, ErrorCode, validation_error
from .models import AuditEntry, IdempotencyRecord
from .principal import Principal, principal_from_request

_registered: set[str] = set()
MAX_KEY_LENGTH = 255


@dataclass(frozen=True)
class CommandSpec:
    name: str


def register_command(name: str) -> CommandSpec:
    if name in _registered:
        raise ValueError(f"command {name!r} is already registered")
    _registered.add(name)
    return CommandSpec(name)


def registered_commands() -> frozenset[str]:
    return frozenset(_registered)


@dataclass(frozen=True)
class CommandContext:
    principal: Principal
    command: str
    key: str

    def audit(
        self,
        *,
        target_type: str,
        target_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
    ) -> None:
        """Append an audit row; it commits or rolls back with the command."""
        AuditEntry.objects.create(
            principal_kind=self.principal.kind,
            principal_id=self.principal.id,
            on_behalf_of=self.principal.on_behalf_of or "",
            command=self.command,
            target_type=target_type,
            target_id=target_id,
            before=before,
            after=after,
            idempotency_key=self.key,
        )


Handler = Callable[[CommandContext], BaseModel]


def _payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _clean_key(raw: str | None) -> str:
    key = (raw or "").strip()
    if not key:
        raise validation_error("Idempotency-Key header is required")
    if len(key) > MAX_KEY_LENGTH or not key.isprintable():
        raise validation_error("Idempotency-Key header is invalid")
    return key


def error_response(exc: CommandError) -> HttpResponse:
    return JsonResponse(exc.body(), status=exc.status)


def run_command(
    request: HttpRequest,
    spec: CommandSpec,
    payload: dict[str, Any],
    idempotency_key: str | None,
    handler: Handler,
    *,
    csrf: bool = True,
) -> HttpResponse:
    """Run `handler` once per (principal, command, key); replay the stored response otherwise."""
    if csrf and check_csrf(request) is not None:
        return error_response(CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "CSRF check failed"))
    try:
        key = _clean_key(idempotency_key)
        principal = principal_from_request(request)
        digest = _payload_hash(payload)
        with transaction.atomic():
            record = IdempotencyRecord(
                principal_kind=principal.kind,
                principal_id=principal.id,
                command=spec.name,
                key=key,
                payload_hash=digest,
            )
            try:
                # The unique constraint decides races: a concurrent twin blocks here until the
                # first request commits, then fails and falls through to the stored response.
                with transaction.atomic():
                    record.save(force_insert=True)
            except IntegrityError:
                stored = IdempotencyRecord.objects.get(
                    principal_kind=principal.kind,
                    principal_id=principal.id,
                    command=spec.name,
                    key=key,
                )
                if stored.payload_hash != digest:
                    raise CommandError(
                        ErrorCode.DUPLICATE,
                        "Idempotency-Key was already used with a different payload",
                    ) from None
                return JsonResponse(stored.response, status=stored.status_code or 200)
            result = handler(CommandContext(principal=principal, command=spec.name, key=key))
            body = {"ok": True, "result": result.model_dump(mode="json")}
            record.status_code = 200
            record.response = body
            record.save(update_fields=["status_code", "response"])
        return JsonResponse(body, status=200)
    except CommandError as exc:
        return error_response(exc)
    except OperationalError:
        return error_response(CommandError(ErrorCode.TRANSIENT, "Temporarily unavailable, retry"))
