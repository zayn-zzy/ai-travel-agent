# Asynchronous planning API

M3 turns one confirmed Trip into a durable planning job and, only after the
publication gate succeeds, an immutable plan version. All endpoints are under
the configured API prefix (`/api/v1` by default) and require the same Cognito
access token and owner checks as the Trip API.

## Start and recover a job

`POST /trips/{trip_id}/plans` requires an `Idempotency-Key` header containing
1–128 ASCII letters, digits, `.`, `_`, `:`, or `-`. The API atomically confirms
the Trip, creates/reuses its Plan, enqueues the job, persists `job.queued`, and
returns HTTP 202:

```json
{
  "plan_id": "...",
  "job_id": "...",
  "status": "queued",
  "events_url": "/api/v1/jobs/.../events",
  "replayed": false
}
```

Reusing the same key for the same request returns the original identifiers and
sets `replayed=true`. Reusing it for another Trip returns 409. A different key
cannot start a second active initial job or replace an already published initial
version.

Clients should persist `plan_id` and `job_id`, poll `GET /jobs/{job_id}` on page
load, then open `GET /jobs/{job_id}/events`. `GET /plans/{plan_id}` supplies the
latest job and current-version pointers, so a refresh does not depend on
browser-only state.

## State and progress

Job states are `queued`, `running`, `needs_input`, `succeeded`, `failed`, and
`cancelled`. `needs_input` is a terminal, user-actionable ambiguity rather than
a technical failure. Stages are monotonic within an attempt:

```text
queued → requirements → research → compose → optimize → budget
       → critique → publish → complete
```

Retrying a recoverable failure creates another bounded attempt on the same job
and restarts progress from `queued`. The polling response includes the latest
persisted event, cancellation state, attempt counters, and only stable error or
question codes—never model questions, user text, provider bodies, or exception
messages. Clients map the finite question-code set to localized guidance.

SSE events use their per-job integer sequence as `id` and one of the stable
`job.*` event names. Send the last processed sequence in `Last-Event-ID`; the
server replays every later persisted event in order. Empty streams emit comment
heartbeats, each database read uses a short transaction, and every connection
has a configured maximum lifetime. A malformed or impossible cursor returns a
sanitized 400 response. When streaming is unavailable, polling is the complete
recovery path.

`POST /jobs/{job_id}/cancel` immediately cancels queued work or records a
cooperative request for a running worker. Stage checkpoints renew its lease and
observe cancellation. Cancelling an already terminal job returns 409.

## Published versions

The read endpoints are:

- `GET /plans/{plan_id}` — aggregate state and current pointers;
- `GET /plans/{plan_id}/versions` — newest-first version page;
- `GET /plans/{plan_id}/versions/{version_no}` — full itinerary snapshot.

A detail response contains ordered days/items, deterministic route durations,
budget status/ranges and cost assumptions, weather or explicit unavailability,
warnings, and source freshness/attribution. Version, day, item, cost, and
version-owned source rows are protected from update/delete by ORM and database
guards. Insert guards allow graph construction only while the owning job is
`running`; a terminal job seals the version against later appended rows.
Publication validates the queued Trip revision and writes the graph, current
pointer, success state, and completion event in one short transaction.

## Worker operation

Run the migration before starting a worker:

```bash
make VENV=services/api/.venv db-upgrade
make VENV=services/api/.venv dev-worker
```

For Compose, `make infra-up` keeps the original API/database/Redis baseline;
after the explicit migration, `make infra-worker-up` starts the optional
`planning` profile. Provider and model credentials come from process environment
or the local untracked `.env`; no credential belongs in source control.

The worker claims PostgreSQL rows with `FOR UPDATE SKIP LOCKED`, a bounded lease,
and a worker/attempt fencing token. It copies a detached Trip snapshot in a
short transaction, performs model/provider work with no session open, checkpoints
progress in separate short transactions, and atomically publishes. An expired
worker cannot checkpoint or publish after another attempt takes ownership.
