from fastapi import FastAPI

from ai_service.health import router as health_router

app = FastAPI(title="ai_service", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(health_router)
