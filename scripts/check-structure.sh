#!/usr/bin/env bash

set -euo pipefail

repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repository_root}"

required_directories=(
  apps/web
  apps/web/app/api/auth
  apps/web/components/errors
  apps/web/features/trips/requirements
  apps/web/lib/auth
  services/api/src/travel_planner
  services/api/src/travel_planner/api/dependencies
  services/api/src/travel_planner/auth
  services/api/src/travel_planner/domains/trips
  services/api/src/travel_planner/providers/contracts
  services/api/src/travel_planner/providers/geocoding
  services/api/src/travel_planner/persistence
  services/api/migrations/versions
  services/api/tests
  services/api/tests/integration/api
  services/api/tests/integration/persistence
  services/api/tests/unit/core
  services/api/tests/unit/observability
  services/api/tests/unit/persistence
  services/api/tests/unit/providers
  packages/api-client/src
  packages/api-client/src/generated
  packages/shared-config
  packages/ui/src
  infra/docker
  infra/terraform
  docs/adr
  docs/api
  docs/costs
)

required_files=(
  .github/workflows/ci.yml
  .github/workflows/infrastructure.yml
  .gitleaks.toml
  AGENTS.md
  README.md
  compose.yaml
  package.json
  pnpm-workspace.yaml
  apps/web/package.json
  apps/web/app/error.tsx
  apps/web/app/global-error.tsx
  apps/web/app/api/auth/login/route.ts
  apps/web/app/api/auth/callback/route.ts
  apps/web/app/api/auth/logout/route.ts
  apps/web/app/api/v1/trips/route.ts
  apps/web/app/trips/new/layout.tsx
  apps/web/app/trips/new/page.tsx
  apps/web/app/trips/new/confirm/page.tsx
  apps/web/components/errors/error-fallback.tsx
  apps/web/features/trips/requirements/draft.ts
  apps/web/features/trips/requirements/trip-confirmation.tsx
  apps/web/features/trips/requirements/trip-draft-provider.tsx
  apps/web/features/trips/requirements/trip-requirements-form.tsx
  apps/web/features/trips/requirements/validation.ts
  apps/web/lib/auth/cognito.ts
  apps/web/tests/error-boundary.test.tsx
  services/api/pyproject.toml
  services/api/uv.lock
  services/api/alembic.ini
  services/api/Dockerfile
  services/api/.dockerignore
  services/api/migrations/env.py
  services/api/migrations/script.py.mako
  services/api/migrations/versions/0001_database_foundation.py
  services/api/migrations/versions/0002_core_travel_models.py
  services/api/openapi.json
  services/api/src/travel_planner/api/dependencies/auth.py
  services/api/src/travel_planner/api/dependencies/database.py
  services/api/src/travel_planner/api/dependencies/health.py
  services/api/src/travel_planner/api/dependencies/users.py
  services/api/src/travel_planner/api/errors.py
  services/api/src/travel_planner/api/routes/metrics.py
  services/api/src/travel_planner/api/routes/trips.py
  services/api/src/travel_planner/api/schemas/errors.py
  services/api/src/travel_planner/api/schemas/trips.py
  services/api/src/travel_planner/auth/security.py
  services/api/src/travel_planner/core/errors.py
  services/api/src/travel_planner/core/readiness.py
  services/api/src/travel_planner/domains/trips/repository.py
  services/api/src/travel_planner/domains/trips/service.py
  services/api/src/travel_planner/main.py
  services/api/src/travel_planner/observability/context.py
  services/api/src/travel_planner/observability/http.py
  services/api/src/travel_planner/observability/logging.py
  services/api/src/travel_planner/observability/metrics.py
  services/api/src/travel_planner/observability/runtime.py
  services/api/src/travel_planner/observability/worker.py
  services/api/src/travel_planner/persistence/base.py
  services/api/src/travel_planner/persistence/database.py
  services/api/src/travel_planner/persistence/models.py
  services/api/src/travel_planner/providers/contracts/__init__.py
  services/api/src/travel_planner/providers/contracts/common.py
  services/api/src/travel_planner/providers/contracts/currency.py
  services/api/src/travel_planner/providers/contracts/errors.py
  services/api/src/travel_planner/providers/contracts/geocoding.py
  services/api/src/travel_planner/providers/contracts/places.py
  services/api/src/travel_planner/providers/contracts/routing.py
  services/api/src/travel_planner/providers/contracts/weather.py
  services/api/src/travel_planner/providers/geocoding/__init__.py
  services/api/src/travel_planner/providers/geocoding/cache.py
  services/api/src/travel_planner/providers/geocoding/factory.py
  services/api/src/travel_planner/providers/geocoding/google.py
  services/api/src/travel_planner/providers/geocoding/rate_limit.py
  services/api/src/travel_planner/providers/google_maps.py
  services/api/src/travel_planner/providers/telemetry.py
  services/api/tests/conftest.py
  services/api/tests/integration/api/__init__.py
  services/api/tests/integration/api/test_health.py
  services/api/tests/integration/api/test_database.py
  services/api/tests/integration/api/test_errors.py
  services/api/tests/integration/api/test_observability.py
  services/api/tests/integration/api/test_authentication.py
  services/api/tests/integration/api/test_trips.py
  services/api/tests/integration/persistence/test_migrations.py
  services/api/tests/integration/persistence/helpers.py
  services/api/tests/integration/persistence/test_transactions.py
  services/api/tests/integration/persistence/test_user_provisioning.py
  services/api/tests/integration/persistence/test_core_models_migration.py
  services/api/tests/unit/core/test_config.py
  services/api/tests/unit/core/test_readiness.py
  services/api/tests/unit/observability/test_context.py
  services/api/tests/unit/observability/test_logging.py
  services/api/tests/unit/observability/test_metrics.py
  services/api/tests/unit/observability/test_worker.py
  services/api/tests/unit/persistence/test_database.py
  services/api/tests/unit/persistence/test_models.py
  services/api/tests/unit/providers/test_architecture.py
  services/api/tests/unit/providers/test_contracts.py
  services/api/tests/unit/providers/test_geocoding_adapter.py
  services/api/tests/unit/test_local_infrastructure.py
  services/api/tests/unit/test_application.py
  scripts/check-local-readiness.py
  scripts/export-openapi.py
  packages/api-client/package.json
  packages/api-client/scripts/generate-openapi.mjs
  packages/api-client/src/generated/schema.ts
  packages/api-client/src/index.ts
  packages/shared-config/package.json
  packages/ui/package.json
  docs/architecture.md
  docs/ci.md
  docs/development-plan.md
  docs/observability.md
  docs/adr/0001-mvp-platform-and-providers.md
  docs/costs/aws-tokyo-mvp-estimate.md
)

for path in "${required_directories[@]}"; do
  if [[ ! -d "${path}" ]]; then
    printf 'missing required directory: %s\n' "${path}" >&2
    exit 1
  fi
done

for path in "${required_files[@]}"; do
  if [[ ! -s "${path}" ]]; then
    printf 'missing or empty required file: %s\n' "${path}" >&2
    exit 1
  fi
done

if find . -path './.git' -prune -o -type f \( -name '.env' -o -name '*.tfstate' -o -name '*.tfplan' \) -print | grep -q .; then
  printf '%s\n' 'forbidden generated or secret-bearing file detected' >&2
  exit 1
fi

printf '%s\n' 'monorepo skeleton is complete'
