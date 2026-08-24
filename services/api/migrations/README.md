# Database migrations

Alembic owns the application schema. The API never calls `metadata.create_all()`
or runs migrations during process startup. Generate and review one reversible
revision for each schema task, then deploy it as a separate release step.

`env.py` reads `TRAVEL_PLANNER_DATABASE_URL` through the validated service
settings. The URL is intentionally absent from `alembic.ini` so credentials are
not committed or emitted by configuration logging.
