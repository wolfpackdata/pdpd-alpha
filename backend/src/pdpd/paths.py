"""Filesystem constants and platform-default resolution for the data directory.

Everything mutable pdpd owns lives under one data directory (spec 07 §1). This module
owns *where* that directory defaults to per platform and the fixed names of the things
inside it. It performs no I/O — it only computes paths.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "pdpd"

# The fixed layout inside a data directory (spec 07 §1).
PGDATA_SUBDIR = "postgres"
BLOBS_SUBDIR = "blobs"
CONFIG_SUBDIR = "config"
SECRETS_SUBDIR = "secrets"
WORK_SUBDIR = "work"
LOGS_SUBDIR = "logs"

SUBDIRS: tuple[str, ...] = (
    PGDATA_SUBDIR,
    BLOBS_SUBDIR,
    CONFIG_SUBDIR,
    SECRETS_SUBDIR,
    WORK_SUBDIR,
    LOGS_SUBDIR,
)

# The instance marker pdpd writes on first init. Reset refuses to touch a directory that
# lacks it — proof that pdpd created what it is about to delete (spec 07 §5).
MARKER_NAME = ".pdpd-instance"

# The per-directory already-running guard (spec 07 §3). By construction it cannot see or
# block an instance on a different directory.
LOCK_NAME = "pdpd.lock"

# Unix domain sockets for the per-instance Postgres cluster live *inside* the data dir so
# nothing leaks to /tmp or /var/run/postgresql (Windows uses TCP only and ignores this).
PG_SOCKET_SUBDIR = f"{WORK_SUBDIR}/pg_sockets"


def platform_default_data_dir() -> Path:
    """The production default data directory for the current platform (spec 07 §1).

    Windows: ``%LOCALAPPDATA%\\pdpd``; macOS: ``~/Library/Application Support/pdpd``;
    Linux/other: ``$XDG_DATA_HOME/pdpd`` (falling back to ``~/.local/share/pdpd``).
    """
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def default_test_data_dir() -> Path:
    """The test-instance default: ``<production default>-test`` (spec 07 §4)."""
    prod = platform_default_data_dir()
    return prod.parent / f"{prod.name}-test"


def normalize(path: Path | str) -> str:
    """Case- and separator-normalized absolute string, for safe path *equality* checks.

    Used by the reset rails to decide whether a resolved directory *is* the production
    default. `os.path.normcase` folds case on Windows; `abspath` collapses `.`/`..`.
    """
    return os.path.normcase(os.path.abspath(os.fspath(path)))
