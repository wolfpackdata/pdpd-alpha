"""Lockfile semantics: per-directory guard, stale reclaim, foreign-PID refusal (spec 07 §3)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from pdpd.lockfile import InstanceAlreadyRunning, InstanceLock, pid_alive

pytestmark = pytest.mark.unit


def _write_lock(path, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": pid}), encoding="utf-8")


def test_acquire_writes_own_pid(tmp_path):
    lock = InstanceLock(tmp_path / "pdpd.lock")
    lock.acquire()
    try:
        assert (tmp_path / "pdpd.lock").exists()
        assert lock.holder_pid() == os.getpid()
    finally:
        lock.release()
    assert not (tmp_path / "pdpd.lock").exists()


def test_release_is_idempotent(tmp_path):
    lock = InstanceLock(tmp_path / "pdpd.lock")
    lock.acquire()
    lock.release()
    lock.release()  # must not raise


def test_reacquire_by_same_process_ok(tmp_path):
    lock = InstanceLock(tmp_path / "pdpd.lock")
    lock.acquire()
    lock.acquire()  # same PID owns it — fine
    lock.release()


def test_stale_lock_is_reclaimed(tmp_path):
    # A finished subprocess yields an almost-certainly-dead PID.
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=10)
    dead_pid = proc.pid
    assert not pid_alive(dead_pid)

    lock_path = tmp_path / "pdpd.lock"
    _write_lock(lock_path, dead_pid)
    assert InstanceLock(lock_path).holder_pid() is None  # stale => unlocked

    InstanceLock(lock_path).acquire()  # reclaims without error
    assert InstanceLock(lock_path).holder_pid() == os.getpid()
    InstanceLock(lock_path).release()


def test_live_foreign_pid_blocks_acquire(tmp_path):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert pid_alive(proc.pid)
        lock_path = tmp_path / "pdpd.lock"
        _write_lock(lock_path, proc.pid)

        with pytest.raises(InstanceAlreadyRunning):
            InstanceLock(lock_path).acquire()
        assert InstanceLock(lock_path).is_locked_by_other() is True
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_different_directories_do_not_interfere(tmp_path):
    """The guard is per-directory: two dirs lock independently (spec 07 §3)."""
    lock_a = InstanceLock(tmp_path / "a" / "pdpd.lock")
    lock_b = InstanceLock(tmp_path / "b" / "pdpd.lock")
    lock_a.acquire()
    lock_b.acquire()  # must not see or block A
    assert lock_a.holder_pid() == os.getpid()
    assert lock_b.holder_pid() == os.getpid()
    lock_a.release()
    lock_b.release()
