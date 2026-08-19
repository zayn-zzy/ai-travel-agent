# Services

Independently runnable backend processes live under this directory.

- `api/` will contain the FastAPI HTTP application and planning worker
  codebase. They share domain modules but run as separate processes.
