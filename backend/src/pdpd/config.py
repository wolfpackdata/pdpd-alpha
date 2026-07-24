"""Per-process configuration resolution — the seam spec 07 exists to protect.

Resolution precedence for every knob is **flag > environment > platform default**, and it
is applied **per process only**: nothing here writes an env var, a config file, or any
machine-wide state. An instance *is* the ``(data dir, port set)`` pair this module produces.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict
from pydantic_settings import BaseSettings, SettingsConfigDict

from pdpd.paths import (
    BLOBS_SUBDIR,
    CONFIG_SUBDIR,
    LOCK_NAME,
    LOGS_SUBDIR,
    MARKER_NAME,
    PG_SOCKET_SUBDIR,
    PGDATA_SUBDIR,
    SECRETS_SUBDIR,
    WORK_SUBDIR,
    normalize,
    platform_default_data_dir,
)

DEFAULT_APP_PORT = 8776
DB_PORT_OFFSET = 1000  # DB port = app port + 1000 (spec 07 §2)
DEFAULT_HOST = "127.0.0.1"  # loopback only — never bind a wildcard address
DEFAULT_DB_NAME = "pdpd"
DEFAULT_DB_USER = "pdpd"


class EnvSettings(BaseSettings):
    """The ``PDPD_*`` environment layer of the resolution chain.

    Read fresh from the process environment on each construction so tests can drive it
    with monkeypatched env vars — exactly how the launchers drive a real process.
    """

    model_config = SettingsConfigDict(env_prefix="PDPD_", extra="ignore")

    data_dir: Path | None = None
    port: int | None = None
    db_port: int | None = None
    host: str | None = None
    pg_bin: Path | None = None


class InstanceConfig(BaseModel):
    """A fully resolved, immutable description of one instance.

    Frozen on purpose: once resolved, the identity of an instance does not shift under it.
    """

    model_config = ConfigDict(frozen=True)

    data_dir: Path
    app_port: int
    db_port: int
    host: str = DEFAULT_HOST
    pg_bin: Path | None = None
    db_name: str = DEFAULT_DB_NAME
    db_user: str = DEFAULT_DB_USER

    # --- layout under the data directory ---------------------------------------------
    @property
    def pgdata(self) -> Path:
        return self.data_dir / PGDATA_SUBDIR

    @property
    def blobs_dir(self) -> Path:
        return self.data_dir / BLOBS_SUBDIR

    @property
    def config_dir(self) -> Path:
        return self.data_dir / CONFIG_SUBDIR

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / SECRETS_SUBDIR

    @property
    def work_dir(self) -> Path:
        return self.data_dir / WORK_SUBDIR

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / LOGS_SUBDIR

    @property
    def socket_dir(self) -> Path:
        return self.data_dir / PG_SOCKET_SUBDIR

    @property
    def marker_path(self) -> Path:
        return self.data_dir / MARKER_NAME

    @property
    def lock_path(self) -> Path:
        return self.data_dir / LOCK_NAME

    # --- derived connection info ------------------------------------------------------
    def database_url(
        self, password: str, *, database: str | None = None, user: str | None = None
    ) -> str:
        """SQLAlchemy URL for this instance's cluster (psycopg v3 driver, loopback TCP).

        ``user`` overrides the connecting role — the migrations/bootstrap path uses the bootstrap
        superuser (:attr:`db_user`, the default), while request-serving connects as the
        least-privilege runtime role (:data:`pdpd.db.roles.APP_ROLE`, D-008).
        """
        from urllib.parse import quote

        db = database if database is not None else self.db_name
        role = user if user is not None else self.db_user
        return (
            f"postgresql+psycopg://{quote(role)}:{quote(password)}@{self.host}:{self.db_port}/{db}"
        )

    def identity(self) -> dict[str, object]:
        """The 'which instance is this?' surface reported by /health (spec 07 §3)."""
        return {
            "data_dir": str(self.data_dir),
            "host": self.host,
            "app_port": self.app_port,
            "db_port": self.db_port,
            "is_production_default": is_production_default(self),
        }


def resolve_config(
    *,
    data_dir: Path | str | None = None,
    port: int | None = None,
    db_port: int | None = None,
    host: str | None = None,
    pg_bin: Path | str | None = None,
) -> InstanceConfig:
    """Resolve one instance's config with **flag > env > default** precedence per knob.

    The keyword arguments are the *flag* layer (whatever the CLI parsed). The environment
    layer is ``PDPD_*``. The default layer is the platform default plus the assumed ports.
    """
    env = EnvSettings()

    resolved_data_dir = (
        data_dir
        if data_dir is not None
        else env.data_dir
        if env.data_dir is not None
        else platform_default_data_dir()
    )
    resolved_port = (
        port if port is not None else env.port if env.port is not None else DEFAULT_APP_PORT
    )
    resolved_db_port = (
        db_port
        if db_port is not None
        else env.db_port
        if env.db_port is not None
        else resolved_port + DB_PORT_OFFSET
    )
    resolved_host = host if host is not None else env.host if env.host is not None else DEFAULT_HOST
    resolved_pg_bin = pg_bin if pg_bin is not None else env.pg_bin

    return InstanceConfig(
        data_dir=Path(resolved_data_dir).expanduser().resolve(),
        app_port=int(resolved_port),
        db_port=int(resolved_db_port),
        host=resolved_host,
        pg_bin=Path(resolved_pg_bin) if resolved_pg_bin is not None else None,
    )


def is_production_default(config: InstanceConfig) -> bool:
    """True iff this instance resolves to the platform production default directory.

    The load-bearing reset rail: destructive resets refuse when this is true (spec 07 §5).
    """
    return normalize(config.data_dir) == normalize(platform_default_data_dir())
