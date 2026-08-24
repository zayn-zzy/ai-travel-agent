# AI Travel Planner API

FastAPI service for the M1 AI Travel Planner requirement-management slice and
the T201 external-provider contract boundary. It
contains real PostgreSQL/PostGIS and Redis probes, the T007 observability/error
boundary, pooled SQLAlchemy transactions, reversible User/Trip migrations,
Amazon Cognito access-token validation, owner-scoped Trip use cases, and strict
provider-neutral DTOs and Protocol ports. Queue execution, real provider
adapters, Plan models, and Agent behavior remain excluded until their dedicated
milestones.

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
- `GET /metrics` exposes the process-local Prometheus registry for private
  scraping, sends `Cache-Control: no-store`, and is intentionally omitted from
  OpenAPI. It is enabled by default only in development/test; staging and
  production must explicitly set `TRAVEL_PLANNER_METRICS_ENABLED=true` after a
  private collector route or security-group rule exists.

PostgreSQL readiness runs through the application-owned SQLAlchemy pool. Redis
continues to use a short-lived client until T301 introduces its long-lived
client/queue boundary.

## Authentication and Trip API

The browser completes Cognito managed login through the Next.js Authorization
Code + PKCE routes. FastAPI accepts only the resulting access token as
`Authorization: Bearer …`; it validates the RS256 signature against a bounded
JWKS cache and checks issuer, `client_id`, `token_use`, issue/expiry timestamps,
and the one-hour project lifetime policy. Staging and production fail closed
when Cognito settings are missing or contain local placeholders.

The first verified Cognito `sub` is provisioned as an internal `User` without
storing a password or token. Every Trip repository query includes that internal
owner ID. A missing Trip and another user's Trip both return the same sanitized
404, preventing object enumeration.

Authenticated endpoints under the default `/api/v1` prefix are:

- `POST /trips` — create a structured draft;
- `GET /trips` — cursor-list the current user's active Trips;
- `GET /trips/{trip_id}` — read an owned Trip;
- `PATCH /trips/{trip_id}` — update an unarchived Trip with `revision`;
- `DELETE /trips/{trip_id}` — archive rather than physically delete it.

All controlled and framework failures use `application/problem+json`. Request
validation locations intentionally expose only the request source (for example
`["body"]`), never user-controlled nested keys or rejected values.

## Database lifecycle and transactions

Each API process owns one async SQLAlchemy pool using psycopg3. Pool size,
overflow, checkout timeout, and connection recycle time are bounded settings in
`.env.example`; the deployment connection budget is `(pool size + overflow) ×
processes × replicas`, including future workers.

Use the `DatabaseSession` annotation as the FastAPI use-case boundary. It uses
function-scoped dependency cleanup so the transaction finishes before the HTTP
response is sent. The boundary creates a fresh
`AsyncSession`, commits once after successful completion, rolls back on any
exception or cancellation, and always closes the session. Repositories may
`flush()` but must not commit independently. Never share a session across
concurrent tasks or hold a transaction open while waiting for a provider, LLM,
or SSE client.

## Schema migrations

Start PostgreSQL and export the target `TRAVEL_PLANNER_DATABASE_URL`, then run:

```bash
make db-upgrade                         # upgrade to head
make db-current                         # print the current revision
make db-downgrade                       # revert one revision
make db-downgrade DB_DOWNGRADE_TARGET=base  # disposable DBs only
```

Add `VENV=services/api/.venv` when using the uv-managed environment. Alembic
loads the URL from validated settings; `alembic.ini` never contains credentials.
The API intentionally does not call `create_all()` or migrate during startup.
Schema migration is a separate deployment step so multiple API replicas cannot
race and a failed migration cannot be hidden by process startup.

Revision `0002_core_travel_models` creates users, Trips, anonymous participant
groups, and weighted/hard preferences. Database checks enforce ordered dates,
a maximum inclusive 31-day span, non-negative integer-minor-unit budgets,
uppercase three-letter currencies, at most 20 travelers, bounded text, valid
lifecycle values, positive revisions, and aggregate-local uniqueness.

## OpenAPI contract

The committed `services/api/openapi.json` is exported offline from the
application factory and contains no deployed settings. From the repository
root:

```bash
make VENV=services/api/.venv api-types-generate
make VENV=services/api/.venv contract-check
```

The first check compares application OpenAPI to the JSON snapshot; the second
compares that snapshot to `packages/api-client/src/generated/schema.ts`.

## Provider contracts

`travel_planner.providers.contracts` exposes the five async ports
`PlacesProvider`, `WeatherProvider`, `GeocodingProvider`, `RoutingProvider`, and
`CurrencyProvider`. Their strict frozen Pydantic DTOs use only normalized
coordinates, local dates/IANA timezones, UTC source timestamps, integer route
measurements, and Decimal exchange rates. External identifiers remain opaque
and every returned fact carries a finite freshness window and safe attribution.
Places supports autocomplete with an application-owned UUID session, text
search, location/category nearby search, and explicit details lookup outcomes;
adapters translate the logical session into any supplier-specific token.

Expected negative outcomes are data: geocoding returns matched/ambiguous/no
result, place details return found/not found, route cells return route found/no
route/unavailable, and weather returns forecast/climate normal/unavailable.
Provider-originated empty results retain result-level freshness metadata for
negative caching; the locally rejected outside-forecast-window state has no
fabricated source. `ProviderError` is reserved for technical failures and
derives retryability centrally from its stable category. Contracts never carry
raw responses or SDK objects. T201 performs no network calls and adds no
timeout, cache, quota, or retry implementation; those belong to the T202–T205
adapters.

## Observability contract

Every HTTP response includes `X-Request-ID`, `X-Trace-ID`, and a W3C
`traceparent`. Application logs are single-line JSON and use the same IDs. API
server spans use a fixed attribute allowlist (method, matched route template,
and status only); query strings, request headers, client addresses, and
exception payloads are never captured.
Framework, validation, controlled application, and unexpected errors return a
sanitized `application/problem+json` response with stable `code`, `request_id`,
and `trace_id` fields.

Before T301 publishes a task, it must call `capture_correlation()` and serialize
the resulting strict `CorrelationCarrier` beside the message. The future worker
must deserialize it and invoke `run_observed_worker()` with a code-owned
`WorkerOperation` so its consumer span and logs remain linked to the originating
API span without unbounded metric labels. This contract does not enqueue work
by itself.

Do not expose `/metrics` through a public production route. Do not add request,
trace, job, user, destination, raw path, or exception values to Prometheus
labels. The current image runs one Uvicorn process; multiple process metrics
require an explicit `prometheus-client` multiprocess design first. See
[`docs/observability.md`](../../docs/observability.md) for fields, error schema,
privacy rules, and the API-to-worker sequence.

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

The required backend CI creates a unique empty PostgreSQL database and verifies
`upgrade head → downgrade base → upgrade head`. A SQLite round trip runs in the
ordinary local suite for fast revision-chain feedback; the PostgreSQL test is
skipped locally unless `TRAVEL_PLANNER_MIGRATION_TEST_DATABASE_URL` points to an
administrative disposable test database.

## Package boundaries

- `api/`: HTTP routers, FastAPI dependencies, and Pydantic API schemas.
- `core/`: environment-backed configuration and future cross-cutting policy.
- `domains/trips/`: owner-scoped repositories and deterministic Trip use cases.
- `providers/contracts/`: provider-neutral DTOs, errors, and structural ports;
  `providers/` outside that package contains future adapters. Provider DTOs and
  adapter imports stay out of domains.
- `persistence/`: declarative User/Trip mappings, pooled engine/session factory,
  and the request transaction boundary.
- `jobs/` and `agents/`: asynchronous planning and Agent orchestration added in
  their dedicated milestones.
- `observability/`: JSON logging, W3C propagation, app-scoped metrics, HTTP
  middleware, and the transport-neutral worker execution wrapper.

Health routes remain outside the versioned business prefix. Trip routes are
composed under `TRAVEL_PLANNER_API_PREFIX` (default `/api/v1`).
