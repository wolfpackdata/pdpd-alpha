# pdpd backend

The Python/FastAPI backend for pdpd (ADR 0009). This unit is the **application scaffold**:
the data-directory + port seam (spec 07), a per-instance Postgres cluster, the cloud-ready
seams (blobs / model / secrets), and a health endpoint. No schema, no auth, no UI yet.

## The seam, in one paragraph

An instance **is** its `(data dir, port set)` pair. Everything mutable lives under one data
directory; every listener is one port set. Both resolve **flag > env > platform default**,
**per process only** — nothing is ever written globally. That is what lets a factory-fresh
test instance run beside production without touching its data.

| Knob | Flag | Env | Default |
|---|---|---|---|
| Data directory | `--data-dir` | `PDPD_DATA_DIR` | `%LOCALAPPDATA%\pdpd` · `~/Library/Application Support/pdpd` · `$XDG_DATA_HOME/pdpd` |
| App port | `--port` | `PDPD_PORT` | `8776` |
| DB port | `--db-port` | `PDPD_DB_PORT` | app port + 1000 |
| Postgres binaries | `--pg-bin` | `PDPD_PG_BIN` | standard install locations, then `PATH` |

Data-directory layout: `postgres/` (this instance's own cluster) · `blobs/` · `config/` ·
`secrets/` · `work/` · `logs/` · `.pdpd-instance` (marker) · `pdpd.lock` (per-dir guard).

## Develop

```sh
uv sync                       # create the venv, install deps (needs Python 3.12+)
uv run ruff check .           # lint
uv run ruff format --check .  # format check
uv run pytest                 # full suite (unit + component + acceptance)
uv run pytest -m unit         # fast unit tests only (no Postgres needed)
```

The component and acceptance tests start **real** Postgres clusters in throwaway temp data
directories — they need Postgres 16 binaries discoverable (`PDPD_PG_BIN` or a standard
install location). They never touch the real default data directory.

## Run an instance

Prefer the launchers in the repo root's [`bin/`](../bin). Directly:

```sh
uv run pdpd                   # production defaults
uv run pdpd --port 9000       # override the port for this process only
uv run pdpd --data-dir D:\pdpd-scratch   # override the data dir for this process only
```

## Migrations

Alembic is configured against `pdpd.db.base.Base` but ships **zero** migrations (the schema
is the next unit). It resolves the target database from the active instance's config, or
from `PDPD_DB_URL` if set.

```sh
uv run alembic revision --autogenerate -m "..."   # (next unit)
uv run alembic upgrade head
```
