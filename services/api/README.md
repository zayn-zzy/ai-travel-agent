# AI Travel Planner API

FastAPI service skeleton for the AI Travel Planner backend. This stage contains
application bootstrap code and process health endpoints backed by real
PostgreSQL/PostGIS and Redis probes; travel domains, persistence repositories,
providers, jobs, and Agent behavior are deliberately excluded.

## Requirements

- Python 3.10 or newer

## Local setup

From the repository root:

For the same frozen dependency graph used by CI (recommended):

```bash
uv sync --directory services/api --frozen --extra dev
```

This creates `services/api/.venv`; run focused checks with
`make VENV=services/api/.venv check-api`. The repository requires uv 0.12.5 and
records exact artifacts and hashes in `services/api/uv.lock`.

The standard editable pip setup remains available for Python development:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e 'services/api[dev]'
```

Copy `services/api/.env.example` values into your process environment when
overrides are needed. The service does not load secrets from source-controlled
files. The committed dependency passwords are public local-only placeholders;
deployed environments must inject secret-manager values. On Linux distributions
that separate virtual-environment support, install the OS `python3-venv` package
before creating `.venv`.

## Run

```bash
.venv/bin/python -m uvicorn travel_planner.main:app \
  --app-dir services/api/src \
  --reload
```

Start the local dependencies first with `make infra-up`, or run the entire API
inside that Compose topology. The process endpoints are intentionally outside
the versioned business API:

- `GET /health/live` confirms that the process is running.
- `GET /health/ready` concurrently runs a bounded PostGIS query and authenticated
  Redis PING. It returns HTTP 503 with only `ready`/`not_ready` statuses when
  either dependency is unavailable; connection details and driver errors are
  never included in the response.

The readiness implementation intentionally uses short-lived connections until
T101 introduces the database pool and T301 introduces the long-lived Redis
client/queue boundary.

## Quality checks

```bash
make check-api
```

The focused target runs Ruff linting and formatting checks, strict mypy using
`services/api/pyproject.toml`, and pytest. Individual targets are available as
`make lint-api`, `make typecheck-api`, and `make test-api`.

Container acceptance is separate so the normal suite remains Docker-independent:

```bash
make infra-up       # build/start/wait, then assert both real checks are ready
make infra-check    # repeat the readiness assertion
make infra-status
make infra-down     # preserve PostgreSQL and Redis named volumes
```

## Package boundaries

- `api/`: HTTP routers, FastAPI dependencies, and Pydantic API schemas.
- `core/`: environment-backed configuration and future cross-cutting policy.
- `domains/`: framework-independent travel domain modules added by later tasks.
- `providers/`: adapters for external services; provider DTOs stay out of domains.
- `persistence/`: database mappings and repositories added in T101.
- `jobs/` and `agents/`: asynchronous planning and Agent orchestration added in
  their dedicated milestones.
- `observability/`: logging, metrics, and tracing integration added in T007.

Health routes remain outside the versioned business prefix. Future business
routes are composed under `TRAVEL_PLANNER_API_PREFIX` (default `/api/v1`).
