# Build context is the repository root (uv workspace).
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /usr/local/bin/uv
# WeasyPrint draws the outcome PDF with Pango and needs a font to set text in.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml uv.lock .python-version ./
COPY engine ./engine
COPY ai_service/pyproject.toml ./ai_service/pyproject.toml
COPY backend ./backend
RUN uv sync --locked --no-dev --package backend
WORKDIR /app/backend
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
