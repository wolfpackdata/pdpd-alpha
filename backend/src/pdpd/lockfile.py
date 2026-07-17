"""The per-data-directory already-running guard (spec 07 §3).

A lockfile *inside* the data directory holds the PID of the process that owns the instance.
Because it lives in the data directory, it stops two processes sharing one directory — and
by construction it can neither see nor block an instance running on a *different* directory.
There are no named mutexes, no port assumptions, and no singleton logic anywhere.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


class InstanceAlreadyRunning(RuntimeError):
    """Raised when a live process already holds this data directory's lock."""

    def __init__(self, data_dir: Path, pid: int) -> None:
        self.data_dir = data_dir
        self.pid = pid
        super().__init__(
            f"An instance is already running on {data_dir} (pid {pid}). "
            "Instances are per-directory; a different data directory is unaffected."
        )


def pid_alive(pid: int) -> bool:
    """Cross-platform 'is this PID a live process?' check (no third-party deps)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        SYNCHRONIZE = 0x00100000
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        WAIT_OBJECT_0 = 0x0  # the process handle is signaled => it has terminated
        ERROR_ACCESS_DENIED = 5

        handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # Access-denied means the process exists but is owned by someone else (alive);
            # any other failure (e.g. invalid parameter) means no such process (dead).
            return kernel32.GetLastError() == ERROR_ACCESS_DENIED
        try:
            # Existence is not liveness on Windows: a terminated process whose handle is
            # still open is openable. Ask whether the handle is signaled (terminated).
            return kernel32.WaitForSingleObject(handle, 0) != WAIT_OBJECT_0
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    return True


class InstanceLock:
    """Acquire/release the lockfile for one data directory, with stale-PID reclaim."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._acquired = False

    def _read(self) -> dict[str, object] | None:
        try:
            payload = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def holder_pid(self) -> int | None:
        """PID of a **live** holder, or ``None`` if unlocked or the lock is stale.

        A stale lockfile (holder PID no longer alive) counts as unlocked; it will be
        reclaimed on the next :meth:`acquire`.
        """
        payload = self._read()
        if payload is None:
            return None
        pid = payload.get("pid")
        if not isinstance(pid, int) or not pid_alive(pid):
            return None
        return pid

    def is_locked_by_other(self) -> bool:
        """True iff a *different* live process holds the lock."""
        pid = self.holder_pid()
        return pid is not None and pid != os.getpid()

    def acquire(self) -> None:
        """Take the lock, reclaiming a stale one. Raise if a live foreign process holds it."""
        pid = self.holder_pid()
        if pid is not None and pid != os.getpid():
            raise InstanceAlreadyRunning(self.lock_path.parent, pid)
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        self._acquired = True

    def release(self) -> None:
        """Release the lock if this process owns it. Idempotent."""
        payload = self._read()
        if payload is not None and payload.get("pid") == os.getpid():
            try:
                self.lock_path.unlink()
            except FileNotFoundError:
                pass
        self._acquired = False

    def __enter__(self) -> InstanceLock:
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
