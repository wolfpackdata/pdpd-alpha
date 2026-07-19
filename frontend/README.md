# pdpd frontend

The React + TypeScript + Vite SPA (ADR 0009). Styled from the design-system tokens
([`docs/design/03-design-system.md`](../docs/design/03-design-system.md)) as CSS custom
properties — dark (navy-dark) theme by default; the light theme ships as a parked second
value set of the same properties.

## Commands

From `frontend/`:

- `npm install` — install dependencies.
- `npm run dev` — Vite dev server with hot reload at `http://127.0.0.1:5173`. It proxies
  `/health` and `/api/*` to a running pdpd instance (default `http://127.0.0.1:8776` — the
  production launcher's app port; override with `PDPD_DEV_PROXY`). Start a backend instance
  first (`bin/pdpd` or `bin/pdpd-test`).
- `npm run typecheck` — `tsc --noEmit`.
- `npm test` — vitest (jsdom) smoke tests.
- `npm run build` — typecheck + Vite production build into `frontend/dist/`.

## How it is served

One process per instance serves the app **and** the API. The backend
([`backend/src/pdpd/app/spa.py`](../backend/src/pdpd/app/spa.py)) mounts `frontend/dist` when
it exists, and no-ops when it does not (so the backend and its test suite run without a Node
build). Build the SPA (`npm run build`), then start an instance — it serves the built app at
the instance's address. `PDPD_SPA_DIR` overrides the dist location (per-process).

## Instance identity (spec 07 §3)

Every page shows which instance you are in — the address (`host:port`) — and the **test
instance** carries a visible coral-outline badge. Both come from `/health`
(`instance.is_production_default`). The two instances look identical otherwise: check the
address before anything destructive.
