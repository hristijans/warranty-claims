# warranty-claims

Monorepo: `engine/` (pure package), `backend/` (Django + django-ninja), `frontend/` (Vue 3 + Vite), `infra/`, `documents/`.

## Dev quickstart

```bash
cp .env.example .env        # fill in every empty value; nothing has a default secret
docker compose up -d --wait # postgres, backend, frontend
curl -fs localhost:8000/health/ready
```

Postgres init scripts run only on an empty volume: after changing DB credentials in `.env`, run `docker compose down -v`.

## First accounts

Set the `SEED_*` variables in `.env` (admin and technician required, builder optional), then run:

```bash
docker compose exec backend python manage.py seed_initial_data
```

Frontend: http://localhost:5173 (proxies `/api` to the backend).

## Checks

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run lint-imports && uv run pytest
cd frontend && npm ci && npm run build && npm run typecheck && npx vitest run
```

Toolchain versions: `docs/toolchain-versions.md`.
