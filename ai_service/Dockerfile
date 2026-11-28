# Build context is the repository root (uv workspace).
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml uv.lock .python-version ./
COPY engine ./engine
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY ai_service ./ai_service
RUN uv sync --locked --no-dev --package ai-service
EXPOSE 8001
CMD ["uvicorn", "ai_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
