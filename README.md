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

## API client

The SPA talks to the backend only through a TypeScript client generated from the Ninja OpenAPI schema. After changing any API route or schema, regenerate and commit:

```bash
cd frontend && npm run generate:api   # exports frontend/openapi/auth.json via uv, then writes src/api/generated/
```

CI regenerates both and fails on any diff.

## Checks

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run lint-imports && uv run pytest
cd frontend && npm ci && npm run build && npm run typecheck && npx vitest run
```

Toolchain versions: `docs/toolchain-versions.md`.

## Definition of done

A story is done when all of these hold:

1. The checks above pass: ruff, mypy, import-linter, pytest (engine included), `npm run build`, `npx vitest run` and `npm run test:browser`.
2. If the story changes an API route or schema, the generated client is regenerated and committed.
3. If the story touches Docker Compose, auth, CSRF, cookies, CORS or any environment setting, run the stack smoke check below on a fresh `docker compose up -d --wait` and note the result in the story file. Unit and browser tests do not exercise this wiring.

Stack smoke check:

```bash
docker compose down -v && docker compose up -d --wait
docker compose exec backend python manage.py seed_initial_data
# sign in as the seeded admin in the browser, open Policies, upload a small PDF,
# and see it reach "Ready for review"
```
