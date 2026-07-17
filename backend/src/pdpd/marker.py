"""The instance marker file.

pdpd writes ``.pdpd-instance`` into a data directory on first init. Its presence is proof
that pdpd created the directory's contents — the reset rails refuse to delete anything in a
directory that lacks it (spec 07 §5).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

MARKER_MAGIC = "pdpd-instance-marker"
MARKER_FORMAT_VERSION = 1


def write_marker(marker_path: Path, *, app_port: int, db_port: int) -> dict[str, object]:
    """Create (or refresh) the marker file, returning the payload written."""
    payload: dict[str, object] = {
        "magic": MARKER_MAGIC,
        "format_version": MARKER_FORMAT_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "app_port": app_port,
        "db_port": db_port,
    }
    marker_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def read_marker(marker_path: Path) -> dict[str, object] | None:
    """Return the marker payload, or ``None`` if it is missing or not a pdpd marker."""
    try:
        payload = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("magic") != MARKER_MAGIC:
        return None
    return payload


def has_marker(marker_path: Path) -> bool:
    """True iff a valid pdpd instance marker exists at ``marker_path``."""
    return read_marker(marker_path) is not None
