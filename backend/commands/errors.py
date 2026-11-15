"""The closed error union and response envelopes shared by every command and command-API read."""

from enum import StrEnum
from typing import Literal

from ninja import Schema


class ErrorCode(StrEnum):
    VALIDATION = "Validation"
    STALE_CLAIM_STATE = "StaleClaimState"
    STALE_BASE = "StaleBase"
    PAIR_ALREADY_COVERED = "PairAlreadyCovered"
    NOT_ASKABLE = "NotAskable"
    INSPECTION_CLOSED = "InspectionClosed"
    INSPECTION_DELETED = "InspectionDeleted"
    IN_USE = "InUse"
    FORBIDDEN_PRINCIPAL = "ForbiddenPrincipal"
    ILLEGAL_TRANSITION = "IllegalTransition"
    DUPLICATE = "Duplicate"
    TRANSIENT = "Transient"


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION: 422,
    ErrorCode.STALE_CLAIM_STATE: 409,
    ErrorCode.STALE_BASE: 409,
    ErrorCode.PAIR_ALREADY_COVERED: 409,
    ErrorCode.NOT_ASKABLE: 409,
    ErrorCode.INSPECTION_CLOSED: 409,
    ErrorCode.INSPECTION_DELETED: 409,
    ErrorCode.IN_USE: 409,
    ErrorCode.FORBIDDEN_PRINCIPAL: 403,
    ErrorCode.ILLEGAL_TRANSITION: 409,
    ErrorCode.DUPLICATE: 409,
    ErrorCode.TRANSIENT: 503,
}


class FieldError(Schema):
    """One inline form message; field is the input name, or null for a whole-command failure."""

    field: str | None
    message: str


class InUseDetails(Schema):
    count: int
    things: str  # plural noun of the referencing thing, for "In use by {count} {things}"


class ErrorBody(Schema):
    code: ErrorCode
    message: str
    details: list[FieldError] | InUseDetails | None = None


class ErrorEnvelope(Schema):
    ok: Literal[False]
    error: ErrorBody


class CommandError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        details: list[FieldError] | InUseDetails | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    @property
    def status(self) -> int:
        return HTTP_STATUS[self.code]

    def body(self) -> dict[str, object]:
        error = ErrorBody(code=self.code, message=self.message, details=self.details)
        return {"ok": False, "error": error.model_dump(mode="json")}


def validation_error(message: str, field: str | None = None) -> CommandError:
    return CommandError(ErrorCode.VALIDATION, message, [FieldError(field=field, message=message)])
