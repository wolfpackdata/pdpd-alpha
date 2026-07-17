"""Reset-to-fresh for the test instance, scoped so it cannot hurt production (spec 07 §5).

Every safety rail from spec 07 §5 lives here:

1. It operates **only** on the directory the launcher resolved — the reset takes its target
   from the same :class:`~pdpd.config.InstanceConfig`, never from separate user input.
2. It **refuses** if the target resolves to the production default directory.
3. It **refuses** if the directory lacks the instance marker (delete only what pdpd made).
4. It **refuses** if the instance is still running (the per-directory lockfile).

Production has *no* reset path at all — nothing calls this from the production launcher.
"""

from __future__ import annotations

import shutil

from pdpd.config import InstanceConfig, is_production_default
from pdpd.layout import is_initialized
from pdpd.lockfile import InstanceLock
from pdpd.marker import has_marker
from pdpd.paths import LOCK_NAME, MARKER_NAME, SUBDIRS


class ResetRefused(RuntimeError):
    """A reset was refused by one of the spec 07 §5 safety rails."""


def reset_instance(config: InstanceConfig) -> None:
    """Return the instance at ``config.data_dir`` to factory-fresh, or refuse.

    ``config`` must be the config the launcher itself resolved — see rail 1 above.
    """
    # Rail 2 — never the production default directory.
    if is_production_default(config):
        raise ResetRefused(
            f"refusing to reset {config.data_dir}: it is the production default directory"
        )

    # Rail 3 — only a directory pdpd initialized (has the marker).
    if not has_marker(config.marker_path):
        raise ResetRefused(
            f"refusing to reset {config.data_dir}: no pdpd instance marker "
            f"({MARKER_NAME}) — pdpd will not delete a directory it did not create"
        )

    # Rail 4 — the instance must be stopped.
    lock = InstanceLock(config.lock_path)
    holder = lock.holder_pid()
    if holder is not None:
        raise ResetRefused(
            f"refusing to reset {config.data_dir}: an instance is running (pid {holder}); "
            "stop it first"
        )

    # Delete only the things pdpd created: the fixed subdirs, the marker, and the lockfile.
    for name in SUBDIRS:
        target = config.data_dir / name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=False)
    for name in (MARKER_NAME, LOCK_NAME):
        target = config.data_dir / name
        if target.exists():
            target.unlink()


def can_reset(config: InstanceConfig) -> tuple[bool, str]:
    """Non-throwing preflight: ``(ok, reason)`` for the launcher to report before acting."""
    if is_production_default(config):
        return False, "target is the production default directory"
    if not is_initialized(config):
        return False, "no pdpd instance marker in target directory"
    if InstanceLock(config.lock_path).holder_pid() is not None:
        return False, "an instance is currently running on the target directory"
    return True, "ok"
