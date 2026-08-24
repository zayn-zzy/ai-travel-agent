# AI Travel Planner Web

This Next.js App Router application implements the M1 browser flow:

- Cognito managed login via Authorization Code + S256 PKCE;
- a three-step responsive travel-requirement form;
- a structured confirmation page with an explicit budget basis and pending
  facts;
- session-scoped draft preservation while editing and returning;
- a same-origin Trip proxy that keeps the Cognito access token out of browser
  JavaScript.

## Configuration

Use the repository `.env.example`. The relevant server-only values are:

- `TRAVEL_PLANNER_COGNITO_DOMAIN` — the Cognito managed-login origin;
- `TRAVEL_PLANNER_COGNITO_CLIENT_ID` — optional Web public-client override;
  otherwise `TRAVEL_PLANNER_COGNITO_AUDIENCE` is used;
- `TRAVEL_PLANNER_WEB_ORIGIN` — exact callback/sign-out origin;
- `TRAVEL_PLANNER_API_BASE_URL` — FastAPI origin used only by route handlers.

Register `${TRAVEL_PLANNER_WEB_ORIGIN}/api/auth/callback` as an allowed Cognito
callback URL and `${TRAVEL_PLANNER_WEB_ORIGIN}/` as an allowed sign-out URL.
Use a public app client without a client secret, authorization-code grant only,
and PKCE. Deployed Web origins must use HTTPS; local loopback HTTP is accepted
for development.

The access-token cookie is HttpOnly, SameSite=Lax, Secure on HTTPS, scoped to
`/`, and capped at one hour. The callback discards ID and refresh tokens. An
expired session returns the user to managed login while preserving the form
draft in the current tab.

## Routes

- `GET /api/auth/login` — start state-bound PKCE login;
- `GET /api/auth/callback` — verify state, redeem the code, establish session;
- `POST /api/auth/logout` — clear local session and enter Cognito logout;
- `POST /api/v1/trips` — server-only authenticated proxy to FastAPI;
- `/trips/new` — accessible multistep requirements form;
- `/trips/new/confirm` — structured confirmation and save action.

## Commands

Run from the repository root:

```bash
pnpm --filter @ai-travel/web dev
pnpm --filter @ai-travel/web check
pnpm --filter @ai-travel/web build
```

`check` runs ESLint, Next route-type generation, strict TypeScript, and Vitest.
The form uses semantic fieldsets/labels, error summaries and deterministic focus
management; its single-column mobile layout gains wider-screen grids at the
`sm`/`lg` breakpoints.

## Boundaries

- `app/api/auth/`: server-only Cognito session lifecycle;
- `app/api/v1/`: same-origin API proxy routes;
- `features/trips/requirements/`: generated-type-derived draft, validation,
  multistep form, confirmation, and submission;
- `tests/`: route security, generated-client submission, accessibility state,
  responsive classes, validation parity, and draft-preservation tests.

Core API DTOs must be imported from `@ai-travel/api-client`; do not hand-write
parallel Trip request/response interfaces.
