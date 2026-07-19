"""The single Alembic upgrade path — the one place migrations get applied.

Both launchers reach an instance's cluster through :func:`pdpd.runtime.bring_up`, and
bring-up calls :func:`upgrade_to_head` after the cluster starts and before the app serves.
Every programmatic bring-up (tests included) travels the same path, so no instance ever
serves against an unmigrated cluster (issue #20).

``alembic upgrade head`` is idempotent: it applies only the migrations the cluster is
missing and is a no-op once the cluster is already at head, so it is safe on every boot.
"""

from __future__ import annotations

import os
from pathlib import Path

from pdpd.config import InstanceConfig

# migrations live next to this package: .../pdpd/migrations (env.py + versions/).
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


class MigrationError(RuntimeError):
    """Applying the Alembic migrations to an instance's cluster failed."""


def upgrade_to_head(config: InstanceConfig, password: str) -> None:
    """Run ``alembic upgrade head`` against ``config``'s running cluster.

    Migrations flow through ``migrations/env.py``, pointed at this exact instance via the
    ``PDPD_DB_URL`` override — so whichever data dir / port the launcher resolved is the
    cluster the schema lands on, not whatever the bare environment would resolve. The
    override is set process-locally and restored in ``finally`` (never written machine-wide).

    Raises :class:`MigrationError` on failure, so the caller can abort boot before serving.
    """
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))

    previous = os.environ.get("PDPD_DB_URL")
    os.environ["PDPD_DB_URL"] = config.database_url(password)
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001 — re-raised as a clear, boot-aborting error
        raise MigrationError(
            f"failed to apply database migrations to the instance at {config.data_dir}: {exc}"
        ) from exc
    finally:
        if previous is None:
            os.environ.pop("PDPD_DB_URL", None)
        else:
            os.environ["PDPD_DB_URL"] = previous
