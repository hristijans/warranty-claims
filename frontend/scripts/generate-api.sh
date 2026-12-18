#!/usr/bin/env bash
# Regenerate the committed OpenAPI schema and TypeScript types. Single path for dev and CI.
set -euo pipefail
cd "$(dirname "$0")/.."

# Dummy, non-secret values so Django settings import; schema export never touches the database.
export_schema() {
  (
    cd ../backend
    DJANGO_SECRET_KEY=schema-export-only POSTGRES_HOST=localhost POSTGRES_DB=schema \
      POSTGRES_APP_USER=schema POSTGRES_APP_PASSWORD=schema \
      uv run python manage.py export_openapi_schema --api "$1" --indent 2
  ) > "openapi/$2.json.tmp"
  mv "openapi/$2.json.tmp" "openapi/$2.json"
}

export_schema accounts.api.api auth
export_schema catalog.api.api catalog
export_schema policies.api.api policies
export_schema customers.api.api customers
export_schema claims.api.api claims
export_schema notifications.api.api notifications

# The AI service's SSE event union has no HTTP API of its own; export its schema the same way.
(cd .. && uv run python -m ai_service.chat.events) > openapi/chat.json.tmp
mv openapi/chat.json.tmp openapi/chat.json

mkdir -p src/api/generated
npx openapi-typescript openapi/auth.json -o src/api/generated/schema.d.ts
npx openapi-typescript openapi/catalog.json -o src/api/generated/catalog.d.ts
npx openapi-typescript openapi/policies.json -o src/api/generated/policies.d.ts
npx openapi-typescript openapi/customers.json -o src/api/generated/customers.d.ts
npx openapi-typescript openapi/claims.json -o src/api/generated/claims.d.ts
npx openapi-typescript openapi/notifications.json -o src/api/generated/notifications.d.ts
npx openapi-typescript openapi/chat.json -o src/api/generated/chat.d.ts
