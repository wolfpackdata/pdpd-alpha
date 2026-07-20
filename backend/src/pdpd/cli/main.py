"""``pdpd`` — start an instance (default) or reset a test instance.

The launchers in ``bin/`` set the environment (data dir + ports) per process and invoke
this. Flags override the environment, which overrides the platform defaults. ``--reset`` is
only ever passed by the *test* launcher; the production launcher never offers it, and the
reset rails refuse the production directory even if it somehow is.
"""

from __future__ import annotations

import argparse
import sys

from pdpd.config import resolve_config
from pdpd.lockfile import InstanceAlreadyRunning


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdpd", description="pdpd instance launcher")
    parser.add_argument("--data-dir", default=None, help="override the data directory")
    parser.add_argument("--port", type=int, default=None, help="override the app port")
    parser.add_argument("--db-port", type=int, default=None, help="override the DB port")
    parser.add_argument("--host", default=None, help="override the listen host")
    parser.add_argument("--pg-bin", default=None, help="override the Postgres bin directory")
    parser.add_argument(
        "--reset",
        "--fresh",
        dest="reset",
        action="store_true",
        help="reset the (test) instance to factory-fresh, then exit",
    )
    parser.add_argument(
        "--worker",
        action="store_true",
        help="run in worker mode: attach to a running instance and consume the job queue",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = resolve_config(
        data_dir=args.data_dir,
        port=args.port,
        db_port=args.db_port,
        host=args.host,
        pg_bin=args.pg_bin,
    )

    if args.reset:
        return _do_reset(config)
    if args.worker:
        return _do_worker(config)
    return _do_run(config)


def _do_reset(config) -> int:
    from pdpd.reset import ResetRefused, reset_instance

    try:
        reset_instance(config)
    except ResetRefused as exc:
        print(f"reset refused: {exc}", file=sys.stderr)
        return 2
    print(f"reset: {config.data_dir} returned to factory-fresh")
    return 0


def _do_worker(config) -> int:
    """Worker mode: attach to a running instance's cluster and consume the job queue.

    The worker does not own the instance (the ``pdpd`` server process does) — it attaches to
    the same Postgres over loopback, so the two run side by side (spec 02 §1). It never takes
    the instance lock or starts a cluster; if no instance is running, the DB connection fails
    with a clear error.
    """
    from pdpd.workers.runtime import run_worker

    return run_worker(config)


def _do_run(config) -> int:
    import uvicorn

    from pdpd.app.factory import create_app
    from pdpd.db.migrate import MigrationError
    from pdpd.runtime import bring_up, tear_down

    try:
        runtime = bring_up(config)
    except InstanceAlreadyRunning as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except MigrationError as exc:
        # Never serve a half-migrated instance — abort with a clear message.
        print(f"startup aborted: {exc}", file=sys.stderr)
        return 1

    print(
        f"pdpd instance up: {config.data_dir}\n"
        f"  app  http://{config.host}:{config.app_port}\n"
        f"  db   {config.host}:{config.db_port}",
        flush=True,
    )
    app = create_app(config, engine=runtime.engine, seams=runtime.seams)
    try:
        uvicorn.run(app, host=config.host, port=config.app_port, log_level="info")
    finally:
        tear_down(runtime)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
