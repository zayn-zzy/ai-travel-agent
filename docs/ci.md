# CI baseline and merge policy

T006 defines one repository-wide GitHub Actions workflow at
`.github/workflows/ci.yml`. It runs for every pull request, every push to
`master`, manual dispatches, and merge-queue validation. The required workflow
has no path filters, so its merge check is always reported.

## Required jobs

| Job | Gate | Reproducibility and cache boundary |
|---|---|---|
| `Frontend` | workspace ESLint, TypeScript typecheck, Vitest, and generated-client drift check | Node comes from `.nvmrc`; pnpm comes from `packageManager`; installation uses `pnpm-lock.yaml` with `--frozen-lockfile`; only the content-addressed pnpm store is cached |
| `Backend` | Ruff lint/format, strict mypy, pytest, committed OpenAPI check, and an Alembic round trip on a unique empty PostgreSQL database | Python 3.12; uv 0.12.5; PostGIS 17/3.5 service; installation uses `services/api/uv.lock` with `--frozen`; uv's download/build cache is keyed by the lockfile |
| `Secret scan` | Gitleaks over the complete Git history | Gitleaks CLI image v8.30.1 is pinned by image digest; checkout uses `fetch-depth: 0`; findings are redacted and fail the job |
| `Required checks` | fail-closed result aggregation | runs with `always()` and succeeds only when all three jobs above succeed |

The Compose workflow remains a path-filtered, additional integration check. It
also exercises `upgrade head → downgrade base → upgrade head` through the built
API image against the local PostGIS service. Do
not configure `Compose readiness` as a globally required check: a documentation-
only pull request legitimately does not create that check.

All reusable Actions are pinned to full commit SHAs. Workflows use only
`contents: read`; checkout does not persist credentials. Secret scanning uses
the `pull_request` event and receives no repository secrets, making the same
workflow safe for pull requests from forks. Do not change it to
`pull_request_target`.

## Local equivalent

Install dependencies, then run the required quality gates:

```bash
make bootstrap
make check-ci
```

For a clean backend install from the committed lockfile:

```bash
uv sync --directory services/api --frozen --extra dev
make VENV=services/api/.venv check-api
```

## OpenAPI contract drift

The API contract has two committed stages and both must remain current:

```text
FastAPI application → services/api/openapi.json
                    → packages/api-client/src/generated/schema.ts
```

`scripts/export-openapi.py --check` constructs OpenAPI offline with all
`TRAVEL_PLANNER_*` environment values isolated, then compares deterministic
JSON. The api-client generator uses the official `openapi-typescript` Node API
and compares deterministic TypeScript. Backend tests protect the first edge;
the Frontend job protects the second, so either an unexported API change or an
unregenerated client fails a required job.

Regenerate and review both artifacts deliberately:

```bash
make VENV=services/api/.venv api-types-generate
make VENV=services/api/.venv contract-check
```

Generated declarations must not be edited by hand. Web core DTOs are imports
from `@ai-travel/api-client`; a parallel handwritten Trip interface is a
contract violation even if it happens to typecheck.

When `services/api/pyproject.toml` dependencies change, deliberately regenerate
and review the lockfile with the repository-required uv version:

```bash
uv lock --directory services/api
```

Never hand-edit `uv.lock`, use an unfrozen dependency install in CI, cache
`node_modules` or a virtual environment, or suppress a secret finding by adding
a broad path allowlist. Rotate a real leaked credential before considering a
narrow, reviewed false-positive rule.

## Required GitHub ruleset

The workflow reports failures, but GitHub blocks merging only after a repository
administrator activates a ruleset or classic branch protection rule. After the
`Required checks` job has run at least once, configure **Settings → Rules →
Rulesets** for the default branch:

1. Target branch `master` and set enforcement to `Active`.
2. Require a pull request before merging. A solo repository may use zero required
   approvals; the CI requirement is independent of review count.
3. Require status checks to pass and select the check named exactly
   `Required checks`, with GitHub Actions as its source.
4. Require the branch to be up to date before merging (strict checks).
5. Leave the bypass list empty, and block force pushes and branch deletion.

GitHub's pull-request page may display the check as `CI / Required checks`; the
underlying required context configured by the ruleset is the unique job name
`Required checks`.

## Acceptance procedure

1. Push a feature branch and open a pull request into `master`.
2. Confirm all three worker jobs and `Required checks` succeed on a
   GitHub-hosted runner.
3. Activate the ruleset above and confirm the public branch metadata reports
   `protected: true`.
4. On a disposable validation commit, introduce a deterministic lint or test
   failure. Confirm `Required checks` fails and GitHub disables merge.
5. Revert the validation failure, push again, and confirm the same PR becomes
   mergeable only after the replacement run succeeds.

This failure-and-recovery check proves the external repository rule, not merely
the workflow YAML. Do not merge the deliberately failing validation commit.

## T006 verification record

T006 was verified on pull request
[#1](https://github.com/zayn-zzy/ai-travel-agent/pull/1) on 2026-08-20:

- Repository ruleset
  [`master protection`](https://github.com/zayn-zzy/ai-travel-agent/rules/21080943)
  is active for the default branch. It requires pull requests and the strict
  `Required checks` status check, has no bypass actor, and blocks force pushes
  and deletion.
- Disposable commit `2b6eb7f` added one deterministic failing Vitest assertion.
  In [the negative run](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32347857383),
  `Frontend` and the fail-closed `Required checks` job failed while GitHub
  reported the pull request's `mergeable_state` as `unstable`.
- Revert commit `8eab5ed` removed the probe. In
  [the recovery run](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32348000394),
  `Frontend`, `Backend`, `Secret scan`, and `Required checks` all succeeded, and
  GitHub reported the pull request's `mergeable_state` as `clean`.

The temporary probe does not exist in the resulting tree; its commit and revert
remain in pull request history as an auditable failure-and-recovery exercise.
