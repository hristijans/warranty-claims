from django.http import HttpRequest, HttpResponse
from ninja import NinjaAPI, Schema


class ForbiddenPrincipal(Exception):
    """The signed-in principal's role may not perform this operation."""


class ForbiddenPrincipalOut(Schema):
    error: str = "ForbiddenPrincipal"
    detail: str = "Role not permitted"


def register_error_handlers(api: NinjaAPI) -> None:
    @api.exception_handler(ForbiddenPrincipal)
    def _forbidden(request: HttpRequest, exc: ForbiddenPrincipal) -> HttpResponse:
        return api.create_response(request, ForbiddenPrincipalOut().model_dump(), status=403)
