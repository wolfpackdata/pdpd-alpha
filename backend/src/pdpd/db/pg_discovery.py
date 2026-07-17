"""Locate the PostgreSQL 16 binaries this instance's cluster is driven by.

Discovery order (spec / issue #12): ``PDPD_PG_BIN`` (via config) → standard install
locations for the platform → ``PATH``. We never bundle or download a server; we drive the
one installed on the machine.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Standard install locations to probe, per platform, newest first.
_WINDOWS_LOCATIONS = [
    r"C:\Program Files\PostgreSQL\17\bin",
    r"C:\Program Files\PostgreSQL\16\bin",
    r"C:\Program Files\PostgreSQL\15\bin",
]
_LINUX_LOCATIONS = [
    "/usr/lib/postgresql/17/bin",
    "/usr/lib/postgresql/16/bin",
    "/usr/lib/postgresql/15/bin",
    "/usr/pgsql-16/bin",
]
_MACOS_LOCATIONS = [
    "/opt/homebrew/opt/postgresql@16/bin",
    "/usr/local/opt/postgresql@16/bin",
    "/opt/homebrew/opt/postgresql@15/bin",
    "/Applications/Postgres.app/Contents/Versions/latest/bin",
]


class PgBinariesNotFound(RuntimeError):
    """Raised when no usable PostgreSQL bin directory can be located."""


def exe(bin_dir: Path, name: str) -> Path:
    """Path to a PostgreSQL executable inside ``bin_dir`` (adds ``.exe`` on Windows)."""
    suffix = ".exe" if os.name == "nt" else ""
    return bin_dir / f"{name}{suffix}"


def _has_initdb(bin_dir: Path) -> bool:
    return exe(bin_dir, "initdb").is_file()


def _standard_locations() -> list[str]:
    if sys.platform.startswith("win"):
        return _WINDOWS_LOCATIONS
    if sys.platform == "darwin":
        return _MACOS_LOCATIONS
    return _LINUX_LOCATIONS


def discover_pg_bin(explicit: Path | str | None = None) -> Path:
    """Return a directory containing ``initdb``/``pg_ctl``.

    ``explicit`` (typically ``config.pg_bin``, itself fed by ``PDPD_PG_BIN``) wins. Then the
    platform's standard install locations. Then ``PATH``. Raises :class:`PgBinariesNotFound`
    if none qualifies.
    """
    if explicit is not None:
        bin_dir = Path(explicit)
        if _has_initdb(bin_dir):
            return bin_dir
        raise PgBinariesNotFound(f"PDPD_PG_BIN / pg_bin={bin_dir} does not contain initdb")

    for candidate in _standard_locations():
        bin_dir = Path(candidate)
        if _has_initdb(bin_dir):
            return bin_dir

    on_path = shutil.which("initdb")
    if on_path:
        return Path(on_path).parent

    raise PgBinariesNotFound(
        "No PostgreSQL binaries found. Set PDPD_PG_BIN to your Postgres 16 bin directory."
    )
