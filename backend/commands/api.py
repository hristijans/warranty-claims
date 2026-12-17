"""Service-to-service endpoints owned by the commands app."""

from ninja import NinjaAPI

from .http import register_command_error_handlers

api = NinjaAPI(urls_namespace="commands", docs_url=None, openapi_url=None)
register_command_error_handlers(api)

from .model_call_api import router as model_call_router  # noqa: E402

api.add_router("", model_call_router)
