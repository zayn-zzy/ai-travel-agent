# AI Travel Planner

AI Travel Planner is a Web platform for building sourced, route-aware and
budget-aware travel itineraries, then revising them from user feedback.

The repository is currently at the executable engineering-skeleton stage. It
contains a buildable frontend shell, a typed API bootstrap, shared package
boundaries, and a local PostGIS/Redis/API topology with real readiness probes.
Travel planning, persistence repositories, external providers, and Agent
behavior are not implemented yet.

## Product baseline

- Initial market: Chinese-language travel planning for trips in Japan.
- Frontend: Next.js, TypeScript strict mode, and Tailwind CSS.
- Backend: Python, FastAPI, Pydantic, and PostgreSQL/PostGIS.
- Agent orchestration: OpenAI Agents SDK, added only in its planned milestone.
- Runtime: AWS Tokyo (`ap-northeast-1`).
- External data: Google Places, Geocoding, Routes, Weather, and Maps APIs behind
  provider adapters.

See [the architecture](docs/architecture.md), [the development
plan](docs/development-plan.md), [the CI policy](docs/ci.md), and
[ADR-0001](docs/adr/0001-mvp-platform-and-providers.md) before implementation.

## Repository layout

```text
.
├── apps/
│   └── web/                 # Next.js application shell
├── services/
│   └── api/                 # FastAPI service and future worker codebase
├── packages/
│   ├── api-client/          # OpenAPI-generated TypeScript client (T105)
│   ├── shared-config/       # Shared TypeScript/tooling configuration
│   └── ui/                  # Reusable, domain-neutral UI components
├── infra/
│   ├── docker/              # Local container guidance and version policy
│   └── terraform/           # Cloud infrastructure when activated
├── compose.yaml             # PostGIS, authenticated Redis, and API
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

T002 includes:

- pnpm workspace configuration and reproducible lockfile;
- a Next.js 16 App Router shell with strict TypeScript, Tailwind CSS, ESLint,
  Vitest, and a production build;
- a typed FastAPI application factory with liveness/readiness endpoints,
  Pydantic response schemas, Ruff, mypy, and pytest;
- empty, buildable `api-client` and `ui` package boundaries;
- root installation, development, build, lint, type-check, and test commands.

Not yet available:

- authentication, trip or itinerary APIs;
- provider integrations or persistence;
- travel-planning Agent behavior.

T005 was accepted by running `make infra-up` and direct PostGIS/Redis checks on
a GitHub-hosted Ubuntu runner. T006 was accepted with an active GitHub ruleset
and a real failure-and-recovery exercise on pull request #1. T007 is the next
focused task.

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
make infra-up     # PostGIS + Redis + API; wait and assert real readiness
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
