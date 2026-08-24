# Generated API client

`@ai-travel/api-client` is the only frontend source for core Trip request and
response DTOs. `src/generated/schema.ts` is generated from the committed
`services/api/openapi.json` with `openapi-typescript`; `src/index.ts` exposes
selected generated types and a typed `openapi-fetch` client.

Do not edit generated schema declarations or recreate Trip DTOs in the Web
application. UI-only editing state may refine generated fields, as the trip
draft does, but its field types must originate from `TripCreate`.

From the repository root:

```bash
make VENV=services/api/.venv api-types-generate
make VENV=services/api/.venv contract-check

# TypeScript-only operations after services/api/openapi.json is updated
pnpm --filter @ai-travel/api-client generate
pnpm --filter @ai-travel/api-client check:generated
pnpm --filter @ai-travel/api-client typecheck
```

Contract drift is checked in two stages. Backend tests and
`scripts/export-openapi.py --check` detect drift between FastAPI and
`openapi.json`; this package's check detects drift between `openapi.json` and
the TypeScript output. Both committed artifacts must change in the same review.
