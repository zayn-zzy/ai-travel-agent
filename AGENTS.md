# AI Travel Planner Repository Guidelines

## Required reading

Before changing code, read:

- `docs/architecture.md`
- `docs/development-plan.md`
- applicable decisions under `docs/adr/`
- `docs/observability.md` when changing HTTP, errors, jobs, logging, metrics,
  or tracing

When a nested directory contains another `AGENTS.md`, follow both files; the
nearest file takes precedence for that subtree.

## Working rules

1. Complete one clearly scoped development-plan task at a time.
2. Do not modify files unrelated to the active task.
3. Add tests for every new feature or behavior change.
4. Run the relevant tests after every implementation change.
5. Never put API keys, credentials, or secrets in source code or committed
   configuration.
6. Read runtime configuration from environment variables. Document variables
   in `.env.example` with safe placeholder values.
7. Backend code must use Python type hints. Public API request and response
   bodies must use Pydantic schemas.
8. Frontend code must use TypeScript strict mode. Do not use `any` to bypass a
   domain or API type.
9. Every Agent tool must define a strict input schema, a strict output schema,
   timeout/error handling, and tests using a fake provider. Do not implement
   travel Agent behavior until its development-plan task is active.
10. Keep external provider types behind adapters; do not leak them into domain
    models.
11. At task completion, report changed files, the core implementation, test
    results, and the recommended next task.
12. Preserve the T007 correlation contract: enqueue `CorrelationCarrier`, run
    worker handlers through `run_observed_worker`, and return RFC 9457 errors.
13. Prometheus labels must remain bounded. Never use request, trace, job, user,
    destination, provider, raw-path, or exception values as labels.
14. HTTP server spans use the T007 attribute allowlist only: method, matched
    route template, and response status. Do not capture query strings, headers,
    client addresses, raw path values, exception events, or exception messages.
15. Worker callers must use `WorkerOperation`; adding an operation requires a
    reviewed enum member and bounded-label test.

## Project layout

- `apps/web/`: Next.js frontend.
- `services/api/`: FastAPI API and planning worker codebase.
- `packages/api-client/`: generated TypeScript client from OpenAPI.
- `packages/shared-config/`: shared frontend/tooling configuration.
- `packages/ui/`: reusable presentation components without domain behavior.
- `infra/`: local and cloud infrastructure definitions.
- `docs/`: architecture, ADRs, API notes, and delivery plans.

## Common commands

Install both workspaces and run all quality gates:

```bash
make bootstrap
make check
make check-ci
```

Focused commands:

```bash
make dev-web
make dev-api
make infra-up
make infra-check
make infra-down
pnpm --filter @ai-travel/web test
pnpm ci:frontend
make check-api
bash scripts/check-structure.sh
```

CI dependency changes must update and review `pnpm-lock.yaml` or
`services/api/uv.lock` as applicable. The required aggregate GitHub check is
named `Required checks`; keep it unconditionally present on pull requests. Do
not document commands that the repository cannot run.
