# AI Travel Planner API

Minimal FastAPI service skeleton for the AI Travel Planner backend. This stage
contains only application bootstrap code and process health endpoints; travel
domains, persistence, providers, jobs, and Agent behavior are deliberately
excluded.

## Requirements

- Python 3.10 or newer

## Local setup

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
```

Copy `.env.example` values into your process environment when overrides are
needed. The service does not load secrets from source-controlled files.

## Run

```bash
uvicorn travel_planner.main:app --app-dir src --reload
```

The process endpoints are intentionally outside the versioned business API:

- `GET /health/live` confirms that the process is running.
- `GET /health/ready` confirms that the current skeleton can accept traffic.

Database and Redis checks will be added when those dependencies are introduced.

## Quality checks

```bash
ruff check src tests
ruff format --check src tests
mypy src tests
pytest
```
