# AI Travel Planner

AI Travel Planner is a Web platform for building sourced, route-aware and
budget-aware travel itineraries, then revising them from user feedback.

The repository has completed the M1 requirement-management, M2 external-data,
and M3 asynchronous initial-planning slices. A user can
authenticate through Amazon Cognito, enter and confirm a structured travel
request, and create, list, inspect, revise, or archive only their own Trips.
The slice runs on a pooled SQLAlchemy transaction boundary with reversible
Alembic migrations and a generated OpenAPI TypeScript client. Provider-neutral
Places, Weather, Geocoding, Routing, and Currency DTOs and ports are available.
Google destination geocoding and Places search/details, Open-Meteo Commercial
weather, and Google Routes matrices run behind that neutral boundary with
bounded HTTP and distributed rate-limit policies. Canonical places retain
licensed source metadata, while pure domain services validate schedules,
optimize small day routes, and calculate integer-minor-unit budgets. A durable
PostgreSQL worker now runs a bounded structured Agents SDK workflow, publishes
only validated immutable versions, streams resumable progress, and powers the
itinerary, budget, source, warning, and map views.

## Product baseline

- Initial market: Chinese-language travel planning for trips in Japan.
- Frontend: Next.js, TypeScript strict mode, and Tailwind CSS.
- Backend: Python, FastAPI, Pydantic, and PostgreSQL/PostGIS.
- Agent orchestration: OpenAI Agents SDK behind strict schemas and hard budgets.
- Runtime: AWS Tokyo (`ap-northeast-1`).
- External data: Google Places, Geocoding, Routes, and Maps plus Open-Meteo
  Commercial weather behind provider adapters.

See [the architecture](docs/architecture.md), [the development
plan](docs/development-plan.md), [the CI policy](docs/ci.md), [the observability
contract](docs/observability.md), and
[ADR-0001](docs/adr/0001-mvp-platform-and-providers.md) and
[ADR-0002](docs/adr/0002-async-planning-and-agent-runtime.md) before implementation.

## Repository layout

```text
.
├── apps/
│   └── web/                 # Cognito, requirements, progress, plan results
├── services/
│   └── api/                 # Authenticated API, worker, Agent workflow
├── packages/
│   ├── api-client/          # OpenAPI-generated TypeScript client
│   ├── shared-config/       # Shared TypeScript/tooling configuration
│   └── ui/                  # Reusable, domain-neutral UI components
├── infra/
│   ├── docker/              # Local container guidance and version policy
│   └── terraform/           # Cloud infrastructure when activated
├── compose.yaml             # PostGIS, Redis, API, optional planning worker
└── docs/
    ├── adr/                 # Architecture Decision Records
    ├── costs/               # Versioned cloud cost assumptions
    └── api/                 # API contract notes and generated artifacts
```

Each component owns its dependencies, tests, and build configuration. The root
coordinates documentation and cross-component workflows without coupling
Python packaging to the JavaScript workspace.

## Development status

Completed:

- T001: MVP platform and provider decisions.
- T002: executable monorepo skeleton.
- T003: frontend baseline, local quality gates, and a green GitHub-hosted
  Frontend CI workflow.
- T004: packaged FastAPI backend, strict Python quality gates, layered tests,
  and extensible liveness/readiness endpoints.
- T005: hardened local Compose topology, persistent PostGIS/Redis, containerized
  API, concurrent real dependency probes, AWS Tokyo cost baseline, and a green
  GitHub-hosted Local Infrastructure CI workflow.
- T006: reproducible frontend/backend quality gates, lockfile-aware dependency
  caches, full-history secret scanning, a fail-closed aggregate check, and an
  enforced default-branch ruleset verified by a red-to-green PR exercise.
- T007: W3C-correlated API/worker spans, structured JSON logs, RFC 9457 API and
  Next.js error boundaries, and low-cardinality Prometheus metrics.
- T101: async SQLAlchemy/psycopg pool, request-use-case transaction boundary,
  Alembic baseline, and empty-database upgrade/downgrade acceptance tests.
- T102: constrained User/Trip/Participant/Preference mappings and reversible
  core-travel migration.
- T103: Cognito Authorization Code + PKCE Web session, locally verified access
  tokens, current-user provisioning, and ownership-concealing authorization.
- T104: authenticated create/list/detail/update/archive Trip API with revision
  conflicts and RFC 9457 errors.
- T105: deterministic OpenAPI snapshot, generated TypeScript fetch client, and
  two-stage contract-drift checks.
- T106/T107: accessible responsive multistep requirement form and confirmation
  view with session-scoped draft preservation.
- T201: strict provider-neutral Places, Weather, Geocoding, Routing, and
  Currency DTOs, async Protocol ports, autocomplete/Nearby semantics,
  cacheable normalized result states, and safe error taxonomy guarded by
  architecture tests.
- T202: Google destination geocoding with typed response normalization,
  explicit matched/no-result/ambiguous outcomes, privacy-minimized Redis
  caching, an atomic shared token bucket, bounded timeouts, and sanitized
  provider errors.
- T203: Google Places API (New) autocomplete, text/category search, and details
  normalization with stable deduplication, per-fact freshness/attribution, and
  independent per-method distributed rate limits.
- T204: Open-Meteo Commercial forecast and CMIP6 long-range climate-estimate
  fallback with semantic result labels, normalized CC BY caching, attribution,
  and independent forecast/climate rate limits.
- T205: Google Routes matrix adapter with walking/driving/transit capability
  discovery, deterministic tiling, request-local coordinate deduplication,
  element-based quota admission, and recognizable per-cell degradation.
- T206: canonical Place/provider-reference/Source/citation persistence, a
  reversible PostGIS migration, GiST geography index, and fresh-source nearby
  queries.
- T207: deterministic IANA-timezone schedule, opening-hours, overlap,
  cross-day, travel, buffer, and DST validation.
- T208: bounded cheapest-insertion plus local-search day-route optimization
  that preserves locked starts and appointment windows.
- T209: deterministic integer-minor-unit budget ranges, pricing bases,
  directed Decimal FX snapshots, contingency, and incomplete-data warnings.
- T301–T303: leased/fenced PostgreSQL jobs, persisted resumable events, and
  constrained immutable Plan/PlanVersion snapshot storage.
- T304–T309: pinned Agents SDK runtime, strict model/tool boundaries, sourced
  research, allowlisted composition, deterministic route/budget calculation,
  and a bounded critic/publication gate.
- T310: idempotent enqueue, polling/cancellation/SSE, and owner-scoped version
  APIs for the first plan.
- T311/T312: refresh-safe progress/results with timeline, transport, budget
  assumptions, weather, citations, warnings, Advanced Markers, and list fallback.

T002 includes:

- pnpm workspace configuration and reproducible lockfile;
- a Next.js 16 App Router shell with strict TypeScript, Tailwind CSS, ESLint,
  Vitest, and a production build;
- a typed FastAPI application factory with liveness/readiness endpoints,
  Pydantic response schemas, Ruff, mypy, and pytest;
- empty, buildable `api-client` and `ui` package boundaries;
- root installation, development, build, lint, type-check, and test commands.

Not yet available:

- a concrete currency provider adapter;
- feedback-driven replanning, version diff/activation, and manual locks (M4);
- production retention, load/cost gates, and launch operations (M5).

T005 was accepted by running `make infra-up` and direct PostGIS/Redis checks on
a GitHub-hosted Ubuntu runner. T006 was accepted with an active GitHub ruleset
and a real failure-and-recovery exercise on pull request #1. T007 is covered by
a deterministic HTTP → serialized carrier → worker child-span test. T101–T107
form the completed M1 slice. T201–T209 form the completed M2 provider,
canonical-place, schedule-validation, route-optimization, and
budget-calculation slice. T301–T312 form the completed M3 asynchronous initial
planning slice; see [the planning API protocol](docs/api/planning.md).

## Requirements

- Node.js 24 LTS
- pnpm 10 (Corepack reads the pinned version from `package.json`)
- Python 3.10 or newer with `venv` support
- Docker Engine or Docker Desktop with Compose v2
- GNU Make (optional convenience wrapper)

## Setup

```bash
make bootstrap
```

If the host does not provide Make, run `pnpm install --frozen-lockfile`, then
create a virtual environment and install `services/api[dev]` as documented in
the service README.

## Common commands

```bash
make dev-web      # Next.js development server
make dev-api      # FastAPI development server
make dev-worker   # planning worker; run db-upgrade first
make db-upgrade   # upgrade the configured PostgreSQL schema to Alembic head
make db-current   # show the configured database revision
make api-types-generate # export OpenAPI and regenerate TypeScript bindings
make contract-check # verify both committed contract stages are current
make infra-up     # PostGIS + Redis + API; wait and assert real readiness
make infra-worker-up # optional Compose planning profile, after db-upgrade
make infra-check  # repeat the readiness assertion
make infra-down   # stop containers while preserving named volumes
make structure    # zero-dependency skeleton validation
make lint
make typecheck
make test
make build
make check        # all quality gates
make check-ci     # required CI lint/typecheck/test gates, without build
make check-api    # Ruff, strict mypy, and pytest for FastAPI
pnpm ci:frontend  # exact frontend lint/typecheck/test sequence
```

Do not commit `.env` files, API keys, generated credentials, caches, build
outputs, model traces containing personal data, or provider response dumps.
The defaults in `.env.example` are public local-only placeholders and must not
be reused in any deployed environment.
