# AI Travel Planner web

This package contains the Next.js App Router frontend. The current shell is
intentionally limited to a non-business landing page so later vertical slices
can add features without coupling the application bootstrap to travel domain
logic.

## Requirements

- Node.js 24 (the repository version is recorded in `.nvmrc`)
- Dependencies installed by the repository package manager

## Commands

Run these commands from `apps/web` (or through the matching root workspace
scripts):

```bash
pnpm dev
pnpm build
pnpm lint
pnpm typecheck
pnpm test
pnpm check:ci
```

`pnpm check` and `pnpm check:ci` run linting, strict type checking, and the
deterministic test suite. `pnpm check:ci` is the local equivalent of the
required checks in `.github/workflows/frontend.yml`; run `pnpm build`
separately when validating a production bundle.

## Continuous integration

The frontend workflow runs on every pull request, on pushes to `master`, and on
manual dispatch. Running it unconditionally ensures a required check is always
reported. It installs from the committed lockfile, then runs lint, strict type
checking, and tests through the same `pnpm ci:frontend` gate used locally. The
job has read-only repository permissions and does not receive application
secrets.

## Directory boundaries

- `app/`: App Router layouts, pages, and global styles.
- `components/`: frontend presentation components, grouped by UI concern.
- `features/`: feature-level composition added by later delivery tasks.
- `lib/api/`: generated-client integration; do not hand-write API DTOs here.
- `lib/telemetry/`: browser and server telemetry integration.
- `lib/validation/`: client-side validation adapters.
- `tests/`: cross-cutting frontend tests and test setup.
- `public/`: static assets.
