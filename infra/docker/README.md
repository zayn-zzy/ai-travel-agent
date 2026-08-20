# Local containers

The root `compose.yaml` defines the local dependency topology:

- PostgreSQL 17 with PostGIS 3.5 and a persistent named volume;
- authenticated Redis 7.2 with append-only persistence;
- the FastAPI image, which starts only after both dependencies are healthy and
  is itself healthy only when `/health/ready` succeeds.

Run `make infra-up` from the repository root to build, start, wait for health,
and make a final host-side readiness request. `make infra-down` removes the
containers and network but deliberately preserves both named volumes.

All published ports bind to `127.0.0.1`. The committed passwords are obvious
local-only placeholders so a fresh checkout can start with one command. Copy
`.env.example` to `.env` to override them, keeping PostgreSQL/Redis passwords
and their host/container URL credentials aligned. The two container URLs use
Docker DNS names (`postgres` and `redis`); percent-encode reserved characters
inside URLs without encoding the server password itself. Never reuse this
Compose configuration or its credentials as production secret management.

The PostGIS image initializes the `postgis` extension in the configured default
database. Its healthcheck verifies that extension exists; the application probe
executes `SELECT PostGIS_Version()`. Redis requires authentication both in its
container healthcheck and in the application PING probe.

The upstream `postgis/postgis` image currently publishes `amd64`; Compose sets
that platform explicitly. Docker Desktop on Apple Silicon can use emulation,
with slower startup. Native ARM-only engines need an approved multi-architecture
PostGIS image before running this stack.

## Versions and licenses

| Component | Local version | License note | Alternative |
|---|---|---|---|
| PostgreSQL/PostGIS | PostgreSQL 17 + PostGIS 3.5 | PostgreSQL License; PostGIS GPL-2.0-or-later; Docker image source MIT | PostgreSQL 18/PostGIS 3.6 after its changed volume path is tested |
| Redis | Redis 7.2.14 | BSD-3-Clause; intentionally avoids the licensing change introduced in Redis 7.4 | Valkey 8 (BSD-3-Clause) after ElastiCache compatibility review |
| Python | 3.12.13 slim Bookworm | PSF-2.0; Debian packages retain their upstream licenses | A newer supported 3.12 patch during image maintenance |

Images have no local runtime fee, but Docker Hub anonymous pull limits can
affect clean builds. Production uses managed RDS and ElastiCache rather than
these images; see the [AWS Tokyo cost baseline](../../docs/costs/aws-tokyo-mvp-estimate.md).
