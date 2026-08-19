# Shared packages

Cross-component packages live here. A package must have at least two concrete
consumers or an explicit architecture role; otherwise keep it in its owning
application.

- `api-client/`: generated frontend bindings for the FastAPI OpenAPI contract.
- `shared-config/`: reusable TypeScript and tooling configuration.
- `ui/`: reusable domain-neutral UI components.
