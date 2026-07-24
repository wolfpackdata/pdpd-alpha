"""Component: a real per-instance cluster comes up, /health confirms it, nothing leaks.

Brings up an instance on a throwaway data directory (the launcher's own sequence), starts a
real Postgres 16 cluster under it, hits the health endpoint, and asserts that all mutable
state stayed inside the data directory (spec 07 §1, §6).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import bring_up_free_ports
from pdpd import paths
from pdpd.app.factory import create_app
from pdpd.runtime import tear_down

pytestmark = pytest.mark.component


def test_cluster_starts_and_health_reports_identity(temp_config, tmp_path):
    prod_default = paths.platform_default_data_dir()
    prod_existed_before = prod_default.exists()
    cwd_before = set(os.listdir(os.getcwd()))

    # ``bring_up_free_ports`` may re-resolve ports on a collision (issue #108), so identity is read
    # from the brought-up ``runtime.config`` — the data dir is unchanged, only the port can move.
    runtime = bring_up_free_ports(temp_config)
    config = runtime.config
    try:
        # the cluster is real and running
        assert runtime.cluster.is_running()
        assert (config.pgdata / "PG_VERSION").is_file()

        app = create_app(config, engine=runtime.engine, seams=runtime.seams)
        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "ok"
            assert body["database"]["connected"] is True
            assert body["instance"]["data_dir"] == str(config.data_dir)
            assert body["instance"]["app_port"] == config.app_port
            assert body["instance"]["db_port"] == config.db_port
            assert body["instance"]["is_production_default"] is False
    finally:
        tear_down(runtime)

    # nothing mutable leaked outside the data directory
    assert prod_default.exists() == prod_existed_before, "must not create the prod default dir"
    cwd_after = set(os.listdir(os.getcwd()))
    assert cwd_after == cwd_before, "must not write into the working directory"

    # every marker/lock/subdir lives under the data dir
    assert temp_config.marker_path.parent == temp_config.data_dir
    for child in (paths.MARKER_NAME, paths.LOCK_NAME):
        assert not (Path(os.getcwd()) / child).exists()


def test_lock_blocks_second_bringup_same_dir(temp_config):
    from pdpd.lockfile import InstanceAlreadyRunning, InstanceLock

    runtime = bring_up_free_ports(temp_config)
    try:
        # simulate a *foreign* live holder by rewriting the lock with another live PID
        import subprocess
        import sys

        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            import json

            temp_config.lock_path.write_text(json.dumps({"pid": proc.pid}), encoding="utf-8")
            with pytest.raises(InstanceAlreadyRunning):
                InstanceLock(temp_config.lock_path).acquire()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            # restore our own ownership so tear_down releases cleanly
            import os as _os

            temp_config.lock_path.write_text(json.dumps({"pid": _os.getpid()}), encoding="utf-8")
    finally:
        tear_down(runtime)
