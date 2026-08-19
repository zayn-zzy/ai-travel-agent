#!/usr/bin/env bash

set -euo pipefail

repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repository_root}"

required_directories=(
  apps/web
  services/api/src/travel_planner
  services/api/tests
  packages/api-client/src
  packages/shared-config
  packages/ui/src
  infra/docker
  infra/terraform
  docs/adr
  docs/api
)

required_files=(
  .github/workflows/frontend.yml
  AGENTS.md
  README.md
  package.json
  pnpm-workspace.yaml
  apps/web/package.json
  services/api/pyproject.toml
  services/api/src/travel_planner/main.py
  packages/api-client/package.json
  packages/shared-config/package.json
  packages/ui/package.json
  docs/architecture.md
  docs/development-plan.md
  docs/adr/0001-mvp-platform-and-providers.md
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
