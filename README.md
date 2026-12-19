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

### Running the checks on a small machine

Backend tests need Postgres. A throwaway one with limits keeps a laptop responsive:

```bash
docker run -d --name wc-test-pg --cpus=1 --memory=512m \
  -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test -p 5432:5432 \
  postgres:18 -c fsync=off -c shared_buffers=64MB -c max_connections=30
cd backend && POSTGRES_PASSWORD=test nice -n 19 uv run pytest -q -p no:cacheprovider
cd frontend && nice -n 19 npx vitest run --pool=forks --poolOptions.forks.maxForks=1
docker rm -f wc-test-pg   # when finished
```

Toolchain versions: `docs/toolchain-versions.md`.

## AI drafting of policies

Off by default. Set `POLICY_DRAFTING_ENABLED=1` (backend) and a model for `AI_MODEL_POLICY_DRAFT`
with its `AI_BUDGET_POLICY_DRAFT_TOKENS` (ai_service). After extraction the policy stays
"Ingesting" while the agent drafts; it then reaches "Ready for review" whether drafting worked or
not. `AI_DRAFT_MODE=rag` gives the agent a clause search instead of the whole text and needs
`AI_MODEL_POLICY_EMBED`. Schedule `python manage.py expire_stale_drafts` so a run whose worker
died is closed as failed.

## Evaluation harness (Builder only, no screens)

Set `EVAL_BUILDER_TOKEN` in the backend and ai_service environments.

```bash
cd backend
python manage.py eval seed --policy 1                      # the 12 V / 14.05 V example
python manage.py eval case add --policy 1 --name "..." --answer "Voltage=12" --expected reject
python manage.py eval case list --policy 1
python manage.py eval run engine --version 3 --ci         # fails on a wrongly approved case
python manage.py eval show 5 --ci
python manage.py eval compare 5 6 [--summary] [--save]
# whole drafting pipeline (fake model by default; a real one needs --allow-real-model)
uv run python -m ai_service.evals.pipeline --policy 1 [--mode rag]
```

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
