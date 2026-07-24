"""Shared fixtures.

The product's own isolation seam *is* the test fixture (spec 07 §6): every test that needs
a live instance brings one up on a throwaway data directory with free ports — exactly what
the launcher does. No test ever touches the real platform-default directory.
"""

from __future__ import annotations

import shutil
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from pdpd.config import InstanceConfig, resolve_config


@pytest.fixture(autouse=True)
def _reclaim_tmp_path(tmp_path: Path) -> Iterator[None]:
    """Delete each test's throwaway directory the instant the test finishes.

    Every live instance roots its Postgres cluster's data directory under the test's own
    ``tmp_path`` (spec 07 §6). pytest, however, keeps each session's ``tmp_path`` trees on
    disk until *subsequent* sessions prune them — so across a full suite of hundreds of
    tests the per-test clusters (~40 MB each after ``initdb``) accumulate and exhaust a CI
    runner's disk mid-run. Reclaiming here caps peak usage at the one or two clusters live
    at once instead of letting them pile up for the whole session.

    As an autouse fixture this is set up *first* and therefore finalized *last* — after every
    instance fixture (and every direct ``bring_up``/``tear_down``) has already stopped its
    cluster — so the removal only ever touches stopped clusters. Best-effort: a lingering
    file handle must never turn a passing test red.
    """
    yield
    shutil.rmtree(tmp_path, ignore_errors=True)


def apply_migrations(config: InstanceConfig, password: str) -> None:
    """Run ``alembic upgrade head`` against ``config``'s running cluster.

    Delegates to the product's own single upgrade path (:func:`pdpd.db.migrate.upgrade_to_head`)
    — the very code the launcher runs on bring-up (issue #20) — so a fresh per-instance
    cluster (the spec 07 seam) is proven against exactly the migration path production uses.
    """
    from pdpd.db.migrate import upgrade_to_head

    upgrade_to_head(config, password)


def set_store_tier(engine, store_id, tier: str) -> None:
    """Put a store on ``tier`` directly (M7 unit 1, issue #87).

    Every store is born on **free** (:func:`pdpd.stores.connect.complete_read_connection`), and free
    does not entitle the platform-publish, bulk or credit-pre-buy surfaces. A test that exercises
    one of those is testing a *paid* store, so it says so — here, in one line, rather than by
    accident. Tests use the ORM rather than the tier endpoint on purpose: the endpoint has its own
    dedicated coverage, and a test of publishing should not fail because tier-setting broke.
    """
    import uuid as _uuid

    from pdpd.db.models.identity import Store
    from pdpd.db.session import build_sessionmaker

    sid = store_id if isinstance(store_id, _uuid.UUID) else _uuid.UUID(str(store_id))
    with build_sessionmaker(engine)() as db:
        db.get(Store, sid).tier = tier
        db.commit()


def free_port() -> int:
    """Grab a currently-free localhost TCP port.

    This is a bind-close-rebind allocation (issue #108): the socket is closed before the port is
    handed to Postgres, so the OS may re-hand it in the gap — to ``make_config``'s own second call,
    another fixture, or a concurrent pytest instance. The gap is *not* closed here (keeping the
    socket open would only move the race, and this is the seam every launcher uses); it is absorbed
    by :func:`bring_up_free_ports`, which retries cluster start-up on a fresh port when a bind loses
    the race. **Test infra only** — production port resolution (:func:`pdpd.config.resolve_config`,
    spec 07) is deterministic and untouched: a launcher wants the exact port it was given, not a
    silently different one.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_config(data_dir: Path) -> InstanceConfig:
    """Resolve a config pinned to ``data_dir`` with fresh free ports (flag layer only)."""
    app_port = free_port()
    db_port = free_port()
    return resolve_config(data_dir=data_dir, port=app_port, db_port=db_port)


#: Substrings that mark a cluster start-up failure as a *port collision* (the #108 race), across
#: platforms — POSIX ``Address already in use`` and the Windows Winsock phrasing — plus Postgres'
#: own roll-up when it could bind no socket at all. Matched case-insensitively against the
#: ``ClusterError`` text (which carries the postmaster's stderr). Anything else is a real failure
#: and is re-raised immediately, never retried away.
_PORT_CONFLICT_SIGNATURES = (
    "address already in use",
    "could not bind",
    "could not create any tcp/ip sockets",
    "only one usage of each socket address",
)


def _text_shows_port_conflict(text: str) -> bool:
    low = text.lower()
    return any(sig in low for sig in _PORT_CONFLICT_SIGNATURES)


def is_port_conflict(exc: Exception, config: InstanceConfig | None = None) -> bool:
    """Whether a cluster start-up failure was caused by a taken port (issue #108).

    Postgres reports ``Address already in use`` to its **log file**, and ``pg_ctl start`` only tells
    you to go read it — so the ``ClusterError`` text alone can miss the collision. When a ``config``
    is given this also reads the tail of that instance's ``postgres.log``, which is where the real
    signal lands. The exception-text branch stays a first-class check so a caller (and the unit
    test) can classify a message on its own.
    """
    if _text_shows_port_conflict(str(exc)):
        return True
    if config is not None:
        logfile = config.logs_dir / "postgres.log"
        try:
            return _text_shows_port_conflict(logfile.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return False
    return False


def bring_up_free_ports(config: InstanceConfig, *, attempts: int = 6):
    """:func:`pdpd.runtime.bring_up`, retried on a fresh port when the port is taken (issue #108).

    ``free_port`` allocates a port and closes the socket before Postgres binds it, so on a busy box
    (a second pytest instance, a dev's live pdpd, any unrelated process) the port can be gone by the
    time the cluster starts. Rather than change the production seam to eliminate a race that only
    bites tests, the *test harness* absorbs it: a start-up failure whose signature is a port
    collision (:func:`is_port_conflict`) re-resolves fresh ports on the **same data directory** and
    retries, up to ``attempts`` times. The data dir is unchanged, so ``initdb`` (already run) is a
    no-op on the retry and only the runtime ``-p`` port moves — exactly the bounded retry the issue
    recommends. Any non-port failure, or exhausting the attempts, re-raises the original error.
    """
    from pdpd.db.cluster import ClusterError
    from pdpd.runtime import bring_up

    current = config
    for attempt in range(attempts):
        try:
            return bring_up(current)
        except ClusterError as exc:
            if attempt == attempts - 1 or not is_port_conflict(exc, current):
                raise
            current = make_config(current.data_dir)
    raise AssertionError("unreachable: bring_up_free_ports exhausted without raising")


@pytest.fixture
def config_factory():
    """Return the :func:`make_config` helper for tests that need several configs."""
    return make_config


@pytest.fixture
def instance_factory():
    """Return :func:`bring_up_free_ports` for tests that stand up instances directly (issue #108).

    A test that brings up more than one instance (the two-instances acceptance test) uses this
    instead of a bare ``bring_up`` so it inherits the port-collision retry — the exact resilience
    the flaky-under-concurrency report (#108) asks for."""
    return bring_up_free_ports


@pytest.fixture
def temp_config(tmp_path: Path) -> InstanceConfig:
    """A config on a throwaway data directory — never the real default."""
    return make_config(tmp_path / "instance")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strip any ``PDPD_*`` vars so resolution tests see a known environment."""
    for var in ("PDPD_DATA_DIR", "PDPD_PORT", "PDPD_DB_PORT", "PDPD_HOST", "PDPD_PG_BIN"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def live_instance(temp_config: InstanceConfig) -> Iterator:
    """Bring up a real instance (cluster + engine) and tear it down after the test."""
    from pdpd.runtime import tear_down

    runtime = bring_up_free_ports(temp_config)
    try:
        yield runtime
    finally:
        tear_down(runtime)


@pytest.fixture
def migrated_instance(temp_config: InstanceConfig) -> Iterator:
    """A live instance with ``alembic upgrade head`` already applied to its fresh cluster."""
    from pdpd.runtime import tear_down

    runtime = bring_up_free_ports(temp_config)
    try:
        password = runtime.seams.secrets.get_or_create("pg_superuser_password")
        apply_migrations(temp_config, password)
        yield runtime
    finally:
        tear_down(runtime)


@pytest.fixture
def wired_app(migrated_instance):
    """The full FastAPI app wired to a migrated instance (engine + seams + auth)."""
    from pdpd.app.factory import create_app

    return create_app(
        migrated_instance.config,
        engine=migrated_instance.engine,
        seams=migrated_instance.seams,
    )


@pytest.fixture
def app_client(wired_app) -> Iterator:
    """A ``TestClient`` over the wired app — cookies persist across calls like a browser."""
    from fastapi.testclient import TestClient

    with TestClient(wired_app) as client:
        yield client


@pytest.fixture
def db_session(migrated_instance) -> Iterator:
    """A short-lived ORM session against the migrated instance, for seeding test data."""
    from pdpd.db.session import build_sessionmaker

    maker = build_sessionmaker(migrated_instance.engine)
    session = maker()
    try:
        yield session
    finally:
        session.close()


# --- born-digital / scanned PDF builders (M8 unit 1 source ingest, issue #96) ----------------
# A born-digital PDF is a PDF whose page carries a text content stream; a scanned/image PDF has
# no extractable text. The usability gate's whole job is to tell them apart, so tests need both.
# Building them here (a few hundred bytes, no reportlab/PyMuPDF) keeps the fixtures deterministic
# and license-clean, and available to unit *and* component tests alike.
def _pdf_object(n: int, body: str) -> bytes:
    return f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1")


def _assemble_pdf(objects: list[bytes]) -> bytes:
    import io

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode(
            "latin-1"
        )
    )
    return out.getvalue()


def build_born_digital_pdf(lines: list[str]) -> bytes:
    """A minimal one-page born-digital PDF whose page renders ``lines`` as extractable text."""
    ops = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for line in lines:
        esc = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        ops.append(f"({esc}) Tj")
        ops.append("T*")
    ops.append("ET")
    stream = "\n".join(ops)
    objects = [
        _pdf_object(1, "<< /Type /Catalog /Pages 2 0 R >>"),
        _pdf_object(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        _pdf_object(
            3,
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        ),
        _pdf_object(4, f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"),
        _pdf_object(5, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
    ]
    return _assemble_pdf(objects)


def build_scanned_pdf() -> bytes:
    """A one-page PDF with an empty content stream — no extractable text (a stand-in for a scan)."""
    stream = " "
    objects = [
        _pdf_object(1, "<< /Type /Catalog /Pages 2 0 R >>"),
        _pdf_object(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        _pdf_object(3, "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>"),
        _pdf_object(4, f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"),
    ]
    return _assemble_pdf(objects)


@pytest.fixture
def make_pdf():
    """The born-digital PDF builder — ``make_pdf(["line one", "line two"]) -> bytes``."""
    return build_born_digital_pdf


@pytest.fixture
def scanned_pdf() -> bytes:
    """A text-less (scanned/image) PDF — the usability gate must reject it up front."""
    return build_scanned_pdf()
