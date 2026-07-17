"""Create and validate the on-disk data-directory layout (spec 07 §1)."""

from __future__ import annotations

from pdpd.config import InstanceConfig
from pdpd.marker import has_marker, write_marker
from pdpd.paths import SUBDIRS


def ensure_layout(config: InstanceConfig) -> None:
    """Create the data directory and every fixed subdirectory if absent (idempotent)."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    for name in SUBDIRS:
        (config.data_dir / name).mkdir(parents=True, exist_ok=True)
    # Postgres sockets live under work/ so nothing leaks to /tmp or /var/run (POSIX).
    config.socket_dir.mkdir(parents=True, exist_ok=True)


def is_initialized(config: InstanceConfig) -> bool:
    """True iff this data directory has already been initialized by pdpd."""
    return has_marker(config.marker_path)


def first_init(config: InstanceConfig) -> bool:
    """Ensure the layout exists and write the marker on first init.

    Returns ``True`` when this call performed the first init, ``False`` when the directory
    was already an initialized pdpd instance.
    """
    already = is_initialized(config)
    ensure_layout(config)
    if not already:
        write_marker(config.marker_path, app_port=config.app_port, db_port=config.db_port)
    return not already
