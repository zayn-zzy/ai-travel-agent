#!/usr/bin/env bash

set -euo pipefail

repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repository_root}"

required_directories=(
  apps/web
  services/api/src/travel_planner
  services/api/src/travel_planner/api/dependencies
  services/api/tests
  services/api/tests/integration/api
  services/api/tests/unit/core
  packages/api-client/src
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
  services/api/pyproject.toml
  services/api/uv.lock
  services/api/Dockerfile
  services/api/.dockerignore
  services/api/src/travel_planner/api/dependencies/health.py
  services/api/src/travel_planner/core/readiness.py
  services/api/src/travel_planner/main.py
  services/api/tests/conftest.py
  services/api/tests/integration/api/test_health.py
  services/api/tests/unit/core/test_config.py
  services/api/tests/unit/core/test_readiness.py
  services/api/tests/unit/test_local_infrastructure.py
  services/api/tests/unit/test_application.py
  scripts/check-local-readiness.py
  packages/api-client/package.json
  packages/shared-config/package.json
  packages/ui/package.json
  docs/architecture.md
  docs/ci.md
  docs/development-plan.md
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
