"""Per-instance PostgreSQL cluster lifecycle (spec 07 §1, issue #12).

Each pdpd instance runs its **own** Postgres cluster under ``<data-dir>/postgres`` — never
a shared system service. First run performs ``initdb`` with a generated superuser password
(stored in the data-directory keyring; ``trust`` auth is deliberately avoided). The cluster
binds loopback only, on the instance's derived DB port, and is managed as a child process
tied to the app lifecycle via ``pg_ctl``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time

from pdpd.config import InstanceConfig
from pdpd.db.pg_discovery import discover_pg_bin, exe
from pdpd.seams.secrets import SecretStore

PG_SUPERUSER_PASSWORD_KEY = "pg_superuser_password"


class ClusterError(RuntimeError):
    """A cluster lifecycle operation failed."""


class PgCluster:
    """Drive one instance's PostgreSQL cluster."""

    def __init__(self, config: InstanceConfig, secrets: SecretStore) -> None:
        self.config = config
        self.secrets = secrets
        self.bin_dir = discover_pg_bin(config.pg_bin)

    # --- helpers ----------------------------------------------------------------------
    def _exe(self, name: str) -> str:
        return str(exe(self.bin_dir, name))

    def _clean_env(self) -> dict[str, str]:
        # Strip inherited PG* vars so a developer's shell can't redirect our child cluster.
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        return env

    @property
    def password(self) -> str:
        """The generated superuser password for this cluster (created on demand)."""
        return self.secrets.get_or_create(PG_SUPERUSER_PASSWORD_KEY)

    def is_initialized(self) -> bool:
        return (self.config.pgdata / "PG_VERSION").is_file()

    # --- lifecycle --------------------------------------------------------------------
    def initdb(self) -> None:
        """Initialize the cluster with scram auth and a generated superuser password."""
        if self.is_initialized():
            return
        self.config.pgdata.mkdir(parents=True, exist_ok=True)
        password = self.password

        # initdb reads the superuser password from a file we delete immediately after.
        fd, pwfile = tempfile.mkstemp(dir=str(self.config.secrets_dir), prefix="pw-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(password)
            cmd = [
                self._exe("initdb"),
                "-D",
                str(self.config.pgdata),
                "-U",
                self.config.db_user,
                "--auth-host=scram-sha-256",
                "--auth-local=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
                f"--pwfile={pwfile}",
            ]
            self._run(cmd, "initdb")
        finally:
            try:
                os.unlink(pwfile)
            except OSError:
                pass

    def _server_options(self) -> str:
        """The ``-o`` option string passed to the postmaster."""
        opts = [
            f"-p {self.config.db_port}",
            f"-c listen_addresses={self.config.host}",
        ]
        if os.name != "nt":
            # Keep the unix socket inside the data dir — no /tmp or /var/run leakage.
            opts.append(f"-c unix_socket_directories={self.config.socket_dir}")
        return " ".join(opts)

    def start(self) -> None:
        """Start the cluster (idempotent) and wait for it to accept connections."""
        if not self.is_initialized():
            self.initdb()
        if self.is_running():
            return
        logfile = self.config.logs_dir / "postgres.log"
        logfile.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self._exe("pg_ctl"),
            "start",
            "-D",
            str(self.config.pgdata),
            "-l",
            str(logfile),
            "-w",
            "-t",
            "60",
            "-o",
            self._server_options(),
        ]
        self._run(cmd, "pg_ctl start")
        self.ensure_database()

    def stop(self) -> None:
        """Stop the cluster with a fast shutdown (no-op if already stopped)."""
        if not self.is_initialized() or not self.is_running():
            return
        cmd = [
            self._exe("pg_ctl"),
            "stop",
            "-D",
            str(self.config.pgdata),
            "-m",
            "fast",
            "-w",
            "-t",
            "60",
        ]
        self._run(cmd, "pg_ctl stop")

    def is_running(self) -> bool:
        if not self.is_initialized():
            return False
        # `pg_ctl status` spawns nothing long-lived, so capturing its output is safe here.
        result = subprocess.run(
            [self._exe("pg_ctl"), "status", "-D", str(self.config.pgdata)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=self._clean_env(),
            timeout=30,
        )
        # pg_ctl status: 0 => running, 3 => not running, 4 => bad datadir.
        return result.returncode == 0

    # --- database bootstrap -----------------------------------------------------------
    def ensure_database(self) -> None:
        """Create this instance's application database if it does not yet exist."""
        import psycopg

        last_exc: Exception | None = None
        # pg_ctl -w already waited for the postmaster; retry briefly for auth readiness.
        for _ in range(30):
            try:
                with psycopg.connect(
                    host=self.config.host,
                    port=self.config.db_port,
                    user=self.config.db_user,
                    password=self.password,
                    dbname="postgres",
                    autocommit=True,
                    connect_timeout=3,
                ) as conn:
                    row = conn.execute(
                        "SELECT 1 FROM pg_database WHERE datname = %s",
                        (self.config.db_name,),
                    ).fetchone()
                    if row is None:
                        # Identifier is our own constant, not user input.
                        conn.execute(f'CREATE DATABASE "{self.config.db_name}"')
                return
            except psycopg.OperationalError as exc:  # server not ready yet
                last_exc = exc
                time.sleep(0.5)
        raise ClusterError(f"database not reachable after start: {last_exc}")

    # --- process plumbing -------------------------------------------------------------
    def _run(self, cmd: list[str], what: str, *, timeout: int = 120) -> None:
        # IMPORTANT (Windows especially): never use PIPE/capture_output for a command that
        # spawns the long-lived postmaster (pg_ctl start). The server inherits the write end
        # of the pipe, so reading it to EOF blocks forever even after pg_ctl itself exits and
        # the database is already up. Redirect stdout/stderr to real files instead:
        # subprocess.run then returns as soon as the *direct* child exits, regardless of any
        # grandchild still holding the file open.
        self.config.logs_dir.mkdir(parents=True, exist_ok=True)
        out_fd, out_path = tempfile.mkstemp(dir=str(self.config.logs_dir), suffix=".out")
        err_fd, err_path = tempfile.mkstemp(dir=str(self.config.logs_dir), suffix=".err")
        try:
            with (
                os.fdopen(out_fd, "w+", encoding="utf-8") as out,
                os.fdopen(err_fd, "w+", encoding="utf-8") as err,
            ):
                try:
                    result = subprocess.run(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=err,
                        env=self._clean_env(),
                        timeout=timeout,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise ClusterError(f"{what} timed out after {timeout}s") from exc
                out.seek(0)
                err.seek(0)
                stdout_text = out.read()
                stderr_text = err.read()
        finally:
            for path in (out_path, err_path):
                try:
                    os.unlink(path)
                except OSError:
                    pass  # a grandchild may still hold it on Windows — harmless

        if result.returncode != 0:
            raise ClusterError(
                f"{what} failed (exit {result.returncode})\n"
                f"cmd: {' '.join(cmd)}\n"
                f"stdout: {stdout_text}\nstderr: {stderr_text}"
            )
        # Surface non-fatal server chatter to our stderr for debuggability.
        if stderr_text.strip() and sys.stderr:
            print(stderr_text.strip(), file=sys.stderr)
