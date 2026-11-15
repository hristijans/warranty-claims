from django.http import HttpRequest, HttpResponse
from ninja import NinjaAPI
from ninja.errors import ValidationError as NinjaValidationError

from accounts.errors import ForbiddenPrincipal

from .errors import CommandError, ErrorCode, FieldError
from .service import error_response


def _field_name(loc: list[str | int]) -> str | None:
    names = [str(part) for part in loc if part not in ("body", "query", "path", "header")]
    # Body schemas are wrapped under their parameter name; drop it so the field is the input name.
    return ".".join(names[1:]) if len(names) > 1 else (names[0] if names else None)


def register_command_error_handlers(api: NinjaAPI) -> None:
    """Make errors raised outside the command body (auth, schema) use the closed union."""

    @api.exception_handler(ForbiddenPrincipal)
    def _forbidden(request: HttpRequest, exc: ForbiddenPrincipal) -> HttpResponse:
        return error_response(CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted"))

    @api.exception_handler(NinjaValidationError)
    def _invalid(request: HttpRequest, exc: NinjaValidationError) -> HttpResponse:
        details = [
            FieldError(
                field=_field_name(err.get("loc", [])), message=str(err.get("msg", "Invalid"))
            )
            for err in exc.errors
        ]
        return error_response(CommandError(ErrorCode.VALIDATION, "Invalid input", details))
