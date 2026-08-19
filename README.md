# AI Travel Planner

AI Travel Planner is a Web platform for building sourced, route-aware and
budget-aware travel itineraries, then revising them from user feedback.

The repository is currently at the executable engineering-skeleton stage. It
contains a buildable frontend shell, a typed API bootstrap, shared package
boundaries, and repository-wide quality commands. Travel planning, persistence,
external providers, and Agent behavior are not implemented yet.

## Product baseline

- Initial market: Chinese-language travel planning for trips in Japan.
- Frontend: Next.js, TypeScript strict mode, and Tailwind CSS.
- Backend: Python, FastAPI, Pydantic, and PostgreSQL/PostGIS.
- Agent orchestration: OpenAI Agents SDK, added only in its planned milestone.
- Runtime: AWS Tokyo (`ap-northeast-1`).
- External data: Google Places, Geocoding, Routes, Weather, and Maps APIs behind
  provider adapters.

See [the architecture](docs/architecture.md), [the development
plan](docs/development-plan.md), and [ADR-0001](docs/adr/0001-mvp-platform-and-providers.md)
before implementation.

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
│   ├── docker/              # Local container assets (T005)
│   └── terraform/           # Cloud infrastructure when activated
└── docs/
    ├── adr/                 # Architecture Decision Records
    └── api/                 # API contract notes and generated artifacts
```

Each component owns its dependencies, tests, and build configuration. The root
coordinates documentation and cross-component workflows without coupling
Python packaging to the JavaScript workspace.

## Development status

Completed:

- T001: MVP platform and provider decisions.
- T002: executable monorepo skeleton.

Implemented, awaiting hosted CI verification:

- T003: the frontend baseline and its GitHub Actions workflow. The frozen-lockfile
  install and CI-equivalent lint, strict type-check, and test gates pass locally;
  a real hosted run requires this repository to be pushed to GitHub.

T002 includes:

- pnpm workspace configuration and reproducible lockfile;
- a Next.js 16 App Router shell with strict TypeScript, Tailwind CSS, ESLint,
  Vitest, and a production build;
- a typed FastAPI application factory with liveness/readiness endpoints,
  Pydantic response schemas, Ruff, mypy, and pytest;
- empty, buildable `api-client` and `ui` package boundaries;
- root installation, development, build, lint, type-check, and test commands.

Not yet available:

- PostgreSQL/PostGIS or Redis containers;
- authentication, trip or itinerary APIs;
- provider integrations or persistence;
- travel-planning Agent behavior.

After the first green hosted frontend workflow completes T003 acceptance, T004
is the next focused task. It accepts and extends the backend baseline without
introducing travel-domain behavior outside its scope.

## Requirements

- Node.js 24 LTS
- pnpm 10 (Corepack reads the pinned version from `package.json`)
- Python 3.10 or newer with `venv` support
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
make structure    # zero-dependency skeleton validation
make lint
make typecheck
make test
make build
make check        # all quality gates
pnpm ci:frontend  # exact frontend lint/typecheck/test sequence
```

Do not commit `.env` files, API keys, generated credentials, caches, build
outputs, model traces containing personal data, or provider response dumps.
