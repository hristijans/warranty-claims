from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_service import config
from ai_service.agents.proposals import ProposalClient
from ai_service.chat.hub import EventHub
from ai_service.chat.routes import router as chat_router
from ai_service.chat.service import ChatService
from ai_service.checkpoint import make_checkpointer
from ai_service.graphs.chat import Deps
from ai_service.health import router as health_router
from ai_service.models.audit import BackendAudit
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry
from ai_service.views import ViewReader, open_pool


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Own the AI-role connection pool and the async checkpoint saver for the app's lifetime."""
    if not config.database_configured():
        yield
        return
    pool = open_pool()
    await pool.open(wait=False)  # an unreachable database must not stop health from answering
    app.state.pool = pool
    app.state.views = ViewReader(pool)
    app.state.checkpointer = make_checkpointer(pool)
    audit: BackendAudit | None = None
    proposals: ProposalClient | None = None
    try:
        audit, proposals = BackendAudit(), ProposalClient()
        deps = Deps(
            reader=app.state.views,
            gateway=ModelGateway(ModelRegistry(), audit),
            proposer=proposals,
            emit=lambda _i, _e: None,  # replaced by ChatService.create
        )
        app.state.chat = ChatService.create(app.state.checkpointer, deps, EventHub())
    except RuntimeError:
        pass  # backend settings missing: chat answers 503, the rest of the service still runs
    try:
        yield
    finally:
        if audit is not None:
            await audit.aclose()
        if proposals is not None:
            await proposals.aclose()
        await pool.close()


app = FastAPI(
    title="ai_service", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)
app.include_router(health_router)
app.include_router(chat_router)
