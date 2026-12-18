"""The policies API: one NinjaAPI that mounts each concern's router."""

from ninja import NinjaAPI

from commands.errors import CommandError, ErrorCode
from commands.http import register_command_error_handlers

api = NinjaAPI(urls_namespace="policies", docs_url=None, openapi_url=None)
register_command_error_handlers(api)

from .upload_api import router as upload_router  # noqa: E402

api.add_router("", upload_router)
from .clause_api import router as clause_router  # noqa: E402

api.add_router("", clause_router)

from .agent_api import router as agent_router  # noqa: E402
from .approve_api import router as approve_router  # noqa: E402
from .draft_again_api import router as draft_again_router  # noqa: E402
from .draft_api import router as draft_router  # noqa: E402
from .facts_api import router as facts_router  # noqa: E402
from .guidance_api import router as guidance_router  # noqa: E402
from .questions_api import router as questions_router  # noqa: E402
from .read_api import router as read_router  # noqa: E402
from .review_api import router as review_router  # noqa: E402
from .rules_api import router as rules_router  # noqa: E402
from .simulate_api import router as simulate_router  # noqa: E402
from .version_view_api import router as version_view_router  # noqa: E402
from .worklist_api import router as worklist_router  # noqa: E402

api.add_router("", read_router)
api.add_router("", facts_router)
api.add_router("", rules_router)
api.add_router("", questions_router)
api.add_router("", review_router)
api.add_router("", guidance_router)
api.add_router("", worklist_router)
api.add_router("", draft_router)
api.add_router("", draft_again_router)
api.add_router("", agent_router)
api.add_router("", approve_router)
api.add_router("", version_view_router)
api.add_router("", simulate_router)
__all__ = ["CommandError", "ErrorCode", "api"]
