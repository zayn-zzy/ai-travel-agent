# Observability baseline

T007 establishes one correlation contract for the Web/API boundary and the
future planning worker. It provides structured logs, W3C trace propagation,
sanitized HTTP errors, and process-local Prometheus metrics. It deliberately
does not create a Redis queue, PlanningJob domain model, OTLP collector, or
hosted dashboard; those belong to T301 and the M5 operations tasks.

## Correlation flow

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant Q as Queue message (T301)
    participant W as Worker
    C->>A: HTTP + optional traceparent / X-Request-ID
    A->>A: server span + validated request ID
    A->>Q: CorrelationCarrier JSON
    Q->>W: request_id + traceparent
    W->>W: consumer child span + job_id
    A-->>C: X-Request-ID + X-Trace-ID + traceparent
```

The HTTP and worker spans share a 32-character lowercase trace ID. They have
different 16-character span IDs, and the worker span's parent is the API span
serialized into the carrier. `ContextVar` is used only for concurrency-safe
in-process log enrichment; cross-process continuity depends exclusively on the
strict carrier.

Example carrier:

```json
{
  "request_id": "request-123",
  "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
}
```

`CorrelationCarrier` rejects extra fields, all-zero IDs, and malformed W3C
version `00` values. Inbound `tracestate` is deliberately discarded rather than
allowing a public client to propagate vendor metadata into future exporters or
worker messages. T301 must store this object beside the
job payload, deserialize it before processing, and call `run_observed_worker`.
Request and trace IDs are correlation hints, never authentication or ownership
proof. Public edge infrastructure may restart an untrusted trace according to
its security policy.

## Structured logs

Application logs are one compact JSON object per line on stdout. Uvicorn's
duplicate access logger is disabled; lifecycle/error records propagate through
the JSON handler. Every record has:

- `timestamp`, `level`, `event`, `message`, and `logger`;
- `service`, `service_version`, `environment`, and `component`;
- `request_id`, `trace_id`, and `span_id` while inside an observed execution;
- `job_id` and `parent_span_id` inside a worker execution;
- an allowlisted subset of HTTP, duration, outcome, and error classification
  fields when relevant.

Never log request/response bodies, query strings, Authorization/Cookie headers,
provider payloads, complete prompts, exception messages, connection URLs, or
travelers' free-text requirements. Unknown exceptions are represented only by
their class name and stable error code. The formatter intentionally ignores
arbitrary `LogRecord` extras and exception traceback text. Uvicorn records retain
their severity/logger but use a fixed message so lifespan failure text cannot
bypass this rule.

`TRAVEL_PLANNER_LOG_LEVEL` controls severity and
`TRAVEL_PLANNER_SERVICE_NAME` supplies the stable service identity. A worker
process will override the latter with a distinct code-owned value such as
`travel-planner-worker`.

## HTTP error boundary

Framework 404/405 errors, request validation errors, controlled
`ApplicationError` instances, and unexpected exceptions return
`application/problem+json`. The response follows RFC 9457 and adds stable
correlation fields:

```json
{
  "type": "about:blank",
  "title": "Internal Server Error",
  "status": 500,
  "detail": "The server could not complete the request.",
  "instance": "/api/v1/example",
  "code": "internal_error",
  "request_id": "request-123",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

Validation issues expose only the fixed request source (`body`, `query`, etc.),
allowlisted error categories, and code-owned generic messages; field paths and
mapping keys are omitted because they may be user controlled. Pydantic
validator text/type identifiers, rejected `input`, and
validation context are never returned. Ordinary framework `HTTPException`
detail is also treated as untrusted and replaced by its HTTP reason phrase;
at most 20 validation issues are returned. Only bounded, grammar-checked
`Allow`, `Retry-After`, and `WWW-Authenticate` values can cross that boundary.
Unexpected 500 responses and logs never include `str(exception)`. All observed
API/process responses, including errors, carry `X-Request-ID`, `X-Trace-ID`, and
the current `traceparent`.
Controlled application and validation failures use stable
`urn:ai-travel-planner:problem:*` types; standard protocol and internal errors
use `about:blank` with the corresponding HTTP reason title.

The Next.js App Router has both segment and global error boundaries. They show a
generic Chinese recovery screen, optionally display only a 1–128 character
token-shaped Next.js digest, and call `reset()` on retry; the JavaScript
exception message is never rendered.

## Metrics

`GET /metrics` exposes an application-scoped Prometheus registry outside the
versioned business API and outside OpenAPI. The scrape request is excluded from
its own access metrics and completion logs, but retains the minimal server span
and all three correlation response headers. Responses use `Cache-Control:
no-store`.

| Metric | Labels | Purpose |
|---|---|---|
| `travel_planner_http_requests_total` | `method`, route template, status class | HTTP throughput/outcomes |
| `travel_planner_http_request_duration_seconds` | `method`, route template | Request latency histogram |
| `travel_planner_http_requests_in_progress` | `method` | Current API concurrency |
| `travel_planner_application_errors_total` | `component`, bounded kind | Boundary error rate |
| `travel_planner_worker_executions_total` | code-owned operation, outcome | Worker outcomes |
| `travel_planner_worker_execution_duration_seconds` | code-owned operation, outcome | Worker duration histogram |

Route labels use the matched template, for example `/trips/{trip_id}`. Every
unmatched URL becomes `unmatched`; status labels are `1xx` through `5xx`, and
unrecognized HTTP method tokens become `OTHER`.
Worker operation labels come exclusively from the `WorkerOperation` enum; a
caller cannot supply an arbitrary operation string.
Request, trace, job, user, destination and provider IDs, raw paths, exception
messages, and other unbounded/user-controlled values are forbidden as labels.

The current container runs one Uvicorn process and therefore uses a normal
process-local registry. Before enabling multiple Uvicorn/Gunicorn workers,
adopt and test `prometheus-client` multiprocess mode or scrape each process
independently. The endpoint exposes operational metadata. It is enabled by
default in development/test and not registered by default in staging/production.
An explicit `TRAVEL_PLANNER_METRICS_ENABLED=true` deployment override is allowed
only after a private collector route/security-group rule is in place.

## Tracing scope and operations

The pure ASGI request boundary and worker wrapper create real OpenTelemetry
server and consumer spans and propagate only W3C `traceparent`; baggage and
`tracestate` are not copied into job messages. Server span attributes are
exactly method, matched route template, and response status. Query strings,
request headers, client addresses, raw path values, exception events, and
exception messages are not recorded. The raw `traceparent` header is used only
to establish span context. The API tracer provider is shut down with the
application lifespan; T301 must give the long-lived worker process an equivalent
shutdown hook. The worker wrapper safely records a failure and then re-raises;
T301's runner must not print the original exception or traceback.
No OTLP exporter is enabled in T007, so production spans are not sent
off-process yet. T508 will add an approved collector/exporter, sampling,
the T505-defined retention policy, dashboards, and alerts without expanding
this privacy allowlist.

Local verification:

```bash
make check-api
pnpm ci:frontend
curl -i http://127.0.0.1:8000/health/live
curl -s http://127.0.0.1:8000/metrics
```

The deterministic API-to-worker test captures a carrier during an instrumented
HTTP request, round-trips it through JSON after the HTTP context has reset, and
then invokes the generic worker boundary with a separate worker tracer provider,
metric registry, and service identity. It asserts the shared request/trace IDs,
distinct spans, and exact API-parent-to-worker-child relationship.

### M3 planning jobs and model runs

The planning API stores the validated `CorrelationCarrier` with each durable
job. A worker deserializes that carrier only after claiming and committing the
job lease, then executes the detached handler through `run_observed_worker` with
the code-owned `planning.generate` operation. Provider/model work never keeps a
database session open. Checkpoints, lease renewal, terminal state, version
publication, and Agent audit each use a new short transaction.

Planning events expose only code-owned event/status/stage values, bounded
progress, warning/error codes, version numbers, retry delays, and at most ten
stable question codes. SSE sequence IDs are durable replay cursors but
are never metric labels. The stream repeatedly opens and closes a read
transaction, sends comment heartbeats, and ends after a configured maximum so a
proxy or disconnected browser cannot retain a pool connection indefinitely.

The Agent audit may store the input hash, pinned model snapshot, per-stage token
counts, estimated micro-USD cost, tool count, elapsed time, repair count, and a
stable failure code. It must not store raw prompts, user free text, tool
arguments/results, model reasoning, provider payloads, exception messages, or
credentials. OpenAI Agents SDK trace export is disabled by default; if an
approved deployment enables it, `trace_include_sensitive_data` remains false.
This SDK setting does not disable the application-owned T007 worker span.

Standards and implementation references:

- [W3C Trace Context](https://www.w3.org/TR/trace-context/)
- [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457.html)
- [Prometheus Python ASGI integration](https://prometheus.github.io/client_python/exporting/http/asgi/)
- [Prometheus multiprocess mode](https://prometheus.github.io/client_python/multiprocess/)
- [FastAPI error handling](https://fastapi.tiangolo.com/tutorial/handling-errors/)
