"""Unit: a watch cannot publish — structurally, not by policy (issue #98).

The product's spine is that pdpd never writes to the live store without a person. A background job
that drafts unattended is exactly where that promise would erode first, so the guarantee is pinned
the same two ways M2's editor sandbox pins its own (see ``test_editor_sandbox.py``):

1. **Static:** no module on the watch path names a write capability, builds an adapter, or reaches
   the publish/credit services.
2. **Runtime (isolated subprocess):** importing the watch service does not pull the platform
   registry or any concrete adapter into ``sys.modules``.

The forbidden names are asserted to be real, so the guard cannot pass vacuously.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SRC = Path(__file__).resolve().parents[2] / "src" / "pdpd"

_WATCH_PATH_FILES = [
    _SRC / "sources" / "watch.py",
    _SRC / "sources" / "fleshout.py",
    _SRC / "sources" / "supersession.py",
    _SRC / "sources" / "schedule.py",
    _SRC / "workers" / "watch.py",
    _SRC / "stores" / "notifications.py",
]

# Writing to a store, obtaining an adapter to write with, or metering a publish. A detection is not
# a publish (M6): the credit ledger must not be reachable from here either.
_FORBIDDEN_TOKENS = (
    "write_fields",
    "upload_media",
    "build_adapter",
    "adapters.registry",
    "adapters.shopify",
    "record_meter_debit",
    "stores.publish",
    "stores import publish",
)


def test_no_watch_path_module_can_write_to_a_store_or_meter_a_publish():
    for path in _WATCH_PATH_FILES:
        source = path.read_text(encoding="utf-8")
        for token in _FORBIDDEN_TOKENS:
            assert token not in source, f"{path.name} references forbidden {token!r}"


def test_importing_the_watch_service_loads_no_adapter_or_registry():
    code = (
        "import sys; import pdpd.sources.watch; import pdpd.workers.watch;"
        "leaked = [m for m in sys.modules "
        "if m == 'pdpd.adapters.registry' or m.startswith('pdpd.adapters.shopify')];"
        "assert not leaked, leaked; print('OK')"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout


def test_the_guarded_names_are_real():
    """The capabilities and the meter we forbid exist — the guard is not guarding nothing."""
    from pdpd.adapters.interface import PlatformAdapter
    from pdpd.stores import credits

    assert hasattr(PlatformAdapter, "write_fields")
    assert hasattr(PlatformAdapter, "upload_media")
    assert hasattr(credits, "record_meter_debit")
