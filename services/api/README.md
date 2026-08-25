# AI Travel Planner API

FastAPI and worker service for the completed M1–M3 AI Travel Planner slices. It
contains real PostgreSQL/PostGIS and Redis probes, the T007
observability/error boundary, pooled SQLAlchemy transactions, reversible User/Trip migrations,
Amazon Cognito access-token validation, owner-scoped Trip use cases, and strict
provider-neutral DTOs and Protocol ports. Google destination geocoding and
Places search/details, Open-Meteo Commercial weather, and Google Routes
matrices are concrete adapters. Canonical place/source persistence, schedule
validation, small-day route optimization, and integer budget calculation are
implemented. M3 adds durable leased/fenced planning jobs, resumable SSE,
immutable Plan versions, a bounded structured Agents SDK workflow, atomic
publication, and owner-scoped plan APIs. A concrete currency adapter and
feedback replanning remain future work.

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

PostgreSQL readiness runs through the application-owned SQLAlchemy pool. The
readiness probe continues to use a short-lived Redis client. Provider factories
create bounded HTTPX/Redis resources; the planning runtime enters all four only
while a claimed job runs and closes them on every outcome.

Run `make db-upgrade` before asynchronous work, then use `make dev-worker`.
Compose keeps the worker in the optional `planning` profile; after the explicit
migration, `make infra-worker-up` starts it without changing the API's separate
migration boundary.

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

M3 adds idempotent initial planning, polling, cancellation, persisted SSE, and
immutable Plan/version reads. See
[`docs/api/planning.md`](../../docs/api/planning.md) for the recovery protocol.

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

Revision `0003_place_source_models` creates canonical places, opaque provider
references, source freshness/attribution metadata, and per-fact citations.
PostgreSQL uses `geography(Point,4326)` with an explicit GiST index; the local
SQLite migration path uses a text variant so the full empty-database round trip
remains deterministic. Nearby search is PostgreSQL/PostGIS-only and returns
only places with a non-expired location citation.

Revision `0004_async_planning` adds Plans, leased jobs/events, immutable version
graphs, cost/source bindings, and privacy-minimized AgentRun audits. Database
triggers reject snapshot update/delete operations; composite foreign keys keep
current, based-on, job, day, item, and cost links inside their owner.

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
raw responses or SDK objects. Concrete T202–T205 adapters all use fixed
endpoints, bounded clients, supplier-private response schemas, sanitized
errors, and quota admission; each adapter's cache policy follows its supplier's
terms rather than a shared assumption that all results are cacheable.

## Weather adapter

`travel_planner.providers.weather` implements `WeatherProvider` against the paid
Open-Meteo customer endpoint. The whole requested local-date window is classified
before cache or network access: a window fully inside the configured 16-day horizon
returns `forecast`; a future window extending beyond it uses `/v1/climate` and is
labelled `climate_normal` for T201 compatibility; past dates and dates after
2050-01-01 return source-free `outside_supported_window`. One result never mixes
forecast and climate facts.

The climate path requires an Open-Meteo Professional or Enterprise commercial
plan. Its CMIP6 daily values are a long-range climate estimate, not a weather
forecast and not an official WMO 30-year climatological normal. V1 fixes one
bias-corrected climate model for deterministic response fields and derives only a
coarse condition; it does not generate natural-language summaries or precipitation
probabilities. UI consumers must preserve the Open-Meteo attribution, and climate
views must additionally preserve CMIP6 attribution.

Both paths use fixed HTTPS endpoints, exact unit/field requests, a total AnyIO
deadline, HTTPX timeout, a 1 MiB response ceiling, strict parallel-array/date
validation, sanitized `ProviderError` mapping, and independent Redis token buckets.
CC BY 4.0 permits caching normalized results: cache keys are keyed SHA-256 digests
that reveal neither coordinates nor timezone, entries contain only the neutral DTO,
and forecast/climate/no-coverage results use separate bounded TTLs. Forecast and
climate have separate weighted buckets; one token represents each started
14-day Open-Meteo commercial-call block, so a 31-day request reserves three
tokens atomically. Cache failure fails open to a rate-limited request; limiter failure fails closed. Configure the
server-side credential and policy through the `TRAVEL_PLANNER_OPEN_METEO_API_KEY`
and `TRAVEL_PLANNER_WEATHER_*` variables documented in `.env.example`.

## Geocoding adapter

`travel_planner.providers.geocoding` implements the provider-neutral
`GeocodingProvider` against Google Geocoding API v3. It sends the bounded query,
locale, region bias, and an optional circle converted to geographic bounds. A
strict private response schema normalizes opaque place references, WGS84
coordinates, display/address fields, administrative data, granularity, partial
match state, UTC retrieval/expiry timestamps, and plain-text attribution.
Duplicate references are removed before the caller's result limit is applied:
one remaining candidate is `matched`, two or more are `ambiguous`, and
`ZERO_RESULTS` is normal `no_result` data. The adapter never silently selects
the first ambiguous destination.

Every real request is constrained by both an AnyIO wall-clock deadline and an
HTTPX timeout. The endpoint is a code-owned HTTPS constant, while the resource
factory disables redirects and environment proxy use and bounds both HTTP and
Redis connection pools. JSON content type is required, and responses above 512
KiB are rejected. HTTP status, Google status, network, timeout, quota, permission, and
malformed-response failures are mapped to sanitized `ProviderError` kinds; API
keys, request URLs, raw response bodies, supplier error messages, and
destination text are never logged.

Cache lookup happens before rate-limit admission. Redis keys contain a keyed
SHA-256 digest of the complete neutral request rather than destination text.
Shared cache values contain only schema-versioned provider references and
coordinates for unique, non-partial matches; raw Google payloads, negative
results, formatted addresses, and ambiguous candidates are never stored. A
cache hit is explicitly returned as `coordinates_only` with the initiating
query marked `user_input`, no formatted address, and unknown granularity, so a
consumer cannot mistake licensed coordinates for complete supplier content.
This path is opt-in through `GeocodeRequest.accept_coordinates_only`; its
default `false` bypasses cache reads and performs a fresh lookup for callers
that require complete address fields. The local policy flag is excluded from
the HMAC digest so a full lookup can populate the same coordinate entry. Entries
have one bounded TTL, expired/corrupt entries are discarded, and cache failure
degrades to a live request. The distributed Redis token bucket uses Redis
server time, a separately bounded burst capacity, and one atomic Lua operation. It fails
closed as `unavailable` when admission cannot be established and returns a
bounded `rate_limited` retry delay when empty.

Runtime policy is configured with:

- `TRAVEL_PLANNER_GOOGLE_MAPS_API_KEY` — optional at general API startup, but a
  valid server-side `SecretStr` is required to construct the adapter;
- `TRAVEL_PLANNER_GEOCODING_TIMEOUT_SECONDS` — HTTP and wall-clock deadline;
- `TRAVEL_PLANNER_GEOCODING_CACHE_TTL_SECONDS` — positive coordinate TTL;
- `TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_REQUESTS` and
  `TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_WINDOW_SECONDS` — shared token-bucket
  refill rate and window;
- `TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_BURST` — maximum immediate burst;
- `TRAVEL_PLANNER_GEOCODING_REDIS_TIMEOUT_SECONDS` — caller-side bound for
  Redis cache and limiter operations.

The committed environment example contains no usable provider credential. The
real key must come from a server-side secret manager with API and source
restrictions. Unit tests use injected HTTP/cache/rate-limit doubles and make no
Google or Redis network calls; they cover successful normalization, no result,
ambiguity, timeout, cache policy, atomic admission, failure mapping, and secret
non-disclosure.

## Places adapter

`travel_planner.providers.places` implements autocomplete, text search,
category-only nearby search, and details through Google Places API (New).
Requests use code-owned HTTPS endpoints and exact FieldMasks; the API key is
sent only in `X-Goog-Api-Key`. Autocomplete forwards the caller's UUID session,
while its result remains capped by Google's five-prediction response. Text
search with multiple neutral categories performs one supplier request and a
local OR filter. Category-only requests use Nearby Search with a required
circle and a bounded set of Table A types.

Results preserve provider relevance order while removing duplicate place IDs.
Every place carries Google Maps and third-party attributions, a source URL when
provided, and finite UTC freshness. Unknown opening hours are `None`, known
closed hours are an empty tuple, and 24-hour operation is normalized into seven
standard weekly periods. Full details intentionally request operational fields
needed by planning and therefore currently trigger the Place Details Enterprise
SKU.

Places content and negative results are not stored in Redis. The freshness
timestamps tell consumers when to refetch; they do not grant cache rights.
Redis is used only for three independent token buckets for autocomplete,
search, and details. Runtime policy is configured with
`TRAVEL_PLANNER_PLACES_TIMEOUT_SECONDS`,
`TRAVEL_PLANNER_PLACES_FRESHNESS_SECONDS`,
`TRAVEL_PLANNER_PLACES_NEGATIVE_FRESHNESS_SECONDS`,
`TRAVEL_PLANNER_PLACES_RATE_LIMIT_REQUESTS`,
`TRAVEL_PLANNER_PLACES_RATE_LIMIT_WINDOW_SECONDS`,
`TRAVEL_PLANNER_PLACES_RATE_LIMIT_BURST`, and
`TRAVEL_PLANNER_PLACES_REDIS_TIMEOUT_SECONDS`.

## Routing matrix adapter

`travel_planner.providers.routing` implements the neutral `RoutingProvider`
with Google Routes `computeRouteMatrix`. Capability discovery exposes walking,
driving, and transit with the contract's 10-by-10/100-element bound. Larger
configured HTTP batches are deterministically tiled. Before any supplier call,
the deduplicated matrix's complete `origins × destinations` cost is reserved in
one atomic Redis token-bucket operation; all tiles then share one wall-clock
deadline and reconstruct a complete caller-ordered matrix.

The adapter does not keep a route cache. It only collapses exact duplicate
coordinates within one method call, expands the normalized cells back to every
caller waypoint pair, and discards that map before returning. This is the
entire T205 meaning of “cache” and avoids cross-request retention of Google
distance or duration content. Per-cell route absence is `no_route`; supplier
cell failure is `unavailable`; request/HTTP failures remain sanitized
`ProviderError` values. Walking matrices carry a provider-neutral caution for
the UI. Policy is configured by `TRAVEL_PLANNER_ROUTING_*`; the Google key is
the existing server-side `TRAVEL_PLANNER_GOOGLE_MAPS_API_KEY`.

## Canonical places and deterministic planning services

`travel_planner.persistence.place_models` separates an application-owned
canonical `Place` from opaque provider references and source/citation records.
Each source asserts `application_owned`, `licensed_persistent`, or
`reference_only`; nearby reads accept only the first two and require current
name and location citations whose retrieval time is not in the future.
The schema is not permission to persist supplier content: ingestion must still
apply the source licence, and Google Places details remain request-scoped under
the T203 policy. `find_nearby_places` uses indexed `ST_DWithin`, spheroidal
distance ordering, a stable UUID tie-break, and a fresh location citation.

The remaining M2 services are pure, provider-neutral domain functions:

- `domains.plans.validation.validate_schedule` checks IANA timezone/date
  consistency, overlap, cross-day use, DST wall times, opening-hour freshness,
  closed/unknown states, travel time, and both activity buffers.
- `domains.routing.optimize_day_route` handles at most ten stops with
  constraint-priority cheapest insertion and bounded swap/2-opt improvement;
  locked starts, appointment windows, directed arcs, and the final return leg
  are hard constraints with structured infeasibility.
- `domains.budgeting.calculate_budget` expands fixed/per-occurrence/per-person/
  per-night/per-person-night ranges, applies directed `Decimal` FX snapshots,
  aggregates six categories, rounds integer minor units deterministically, and
  reports missing, stale, or overflowing inputs without presenting a partial
  total as complete.

## Observability contract

Every HTTP response includes `X-Request-ID`, `X-Trace-ID`, and a W3C
`traceparent`. Application logs are single-line JSON and use the same IDs. API
server spans use a fixed attribute allowlist (method, matched route template,
and status only); query strings, request headers, client addresses, and
exception payloads are never captured.
Framework, validation, controlled application, and unexpected errors return a
sanitized `application/problem+json` response with stable `code`, `request_id`,
and `trace_id` fields.

T301 serializes `capture_correlation()` beside each durable job. The worker
deserializes it and invokes `run_observed_worker()` with a code-owned
`WorkerOperation`, so its consumer span and logs remain linked to the originating
API span without unbounded metric labels. Agent audits retain only hashes,
bounded stage usage, tokens, estimated cost, tool counts, and stable status.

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
make db-upgrade     # explicit schema migration before business work
make infra-worker-up # start the optional planning profile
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
- `domains/trips/`: owner-scoped repositories and deterministic Trip use cases;
  `domains/places/`, `domains/plans/`, `domains/routing/`, and
  `domains/budgeting/` contain the M2 catalog queries and pure validators/
  calculators.
- `providers/contracts/`: provider-neutral DTOs, errors, and structural ports;
  `providers/geocoding/`, `providers/places/`, `providers/weather/`, and
  `providers/routing/` contain concrete adapters plus narrow cache/rate-limit
  boundaries. Provider DTOs and adapter imports stay out of domains.
- `persistence/`: declarative User/Trip/Place/Source mappings, pooled
  engine/session factory, and the request transaction boundary.
- `jobs/`: durable queue state, leases/fencing, SSE events, cancellation, and
  the executable worker; `agents/`: strict schemas, SDK adapter, sourced
  research, composition, optimization, critic, and worker runtime.
- `observability/`: JSON logging, W3C propagation, app-scoped metrics, HTTP
  middleware, and the transport-neutral worker execution wrapper.

Health routes remain outside the versioned business prefix. Trip routes are
composed under `TRAVEL_PLANNER_API_PREFIX` (default `/api/v1`).
