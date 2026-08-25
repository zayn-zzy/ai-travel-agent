# Database migrations

Alembic owns the application schema. The API never calls `metadata.create_all()`
or runs migrations during process startup. Generate and review one reversible
revision for each schema task, then deploy it as a separate release step.

`env.py` reads `TRAVEL_PLANNER_DATABASE_URL` through the validated service
settings. The URL is intentionally absent from `alembic.ini` so credentials are
not committed or emitted by configuration logging.

The current head is `0003_place_source_models`. It adds canonical places,
opaque provider references, source metadata, per-fact citations, and the
PostGIS `geography(Point,4326)` GiST index. A SQLite variant keeps the complete
upgrade/downgrade chain runnable without PostGIS; spatial-query acceptance runs
against PostgreSQL with PostGIS in CI.
