"""Unit: THE SANDBOX GUARANTEE — no editor path can reach a live store (issue #33).

M2's binding constraint: nothing in the editor may reach a live store — no route may call an
adapter's **write** capabilities, and ``write_fields`` / ``upload_media`` stay **unreachable**
from every route this milestone adds. This test pins that structurally two ways:

1. **Static:** the editor-path source never names a write capability, never builds an adapter.
2. **Runtime (isolated subprocess):** importing the editor router does not pull the platform
   **registry** or any concrete **adapter** into ``sys.modules`` — the editor cannot obtain a
   live adapter to call at all.

It also asserts the guarded capabilities are *real* (the mock adapter defines them), so the test
is guarding something that exists rather than passing vacuously.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SRC = Path(__file__).resolve().parents[2] / "src" / "pdpd"

# Every module on the editor request path — units 2 and 3. The media path (unit 3) is editor
# territory too: an upload lands in the blob seam, never on a platform (spec 01 §5), so the
# platform's own media upload must stay unreachable from it.
_EDITOR_PATH_FILES = [
    _SRC / "app" / "routers" / "editor.py",
    _SRC / "app" / "routers" / "media.py",
    _SRC / "stores" / "editing.py",
    _SRC / "stores" / "media.py",
    _SRC / "ai" / "editing.py",
    _SRC / "ai" / "fence_mask.py",
    _SRC / "ai" / "prompt_assembly.py",
]

# The adapter write capabilities that must never be reachable from the editor, plus the ways one
# would obtain an adapter instance to call them.
_FORBIDDEN_TOKENS = (
    "write_fields",
    "upload_media",
    "build_adapter",
    "adapters.registry",
    "adapters.shopify",
)


def test_editor_source_never_names_a_write_capability_or_builds_an_adapter():
    for path in _EDITOR_PATH_FILES:
        source = path.read_text(encoding="utf-8")
        for token in _FORBIDDEN_TOKENS:
            assert token not in source, f"{path.name} references forbidden {token!r}"


def test_importing_the_editor_does_not_load_any_adapter_or_registry():
    """Isolated: the editor's import closure excludes the registry and every concrete adapter."""
    code = (
        "import sys; import pdpd.app.routers.editor; import pdpd.app.routers.media;"
        "leaked = [m for m in sys.modules "
        "if m == 'pdpd.adapters.registry' or m.startswith('pdpd.adapters.shopify')];"
        "assert not leaked, leaked; print('OK')"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout


def test_the_guarded_write_capabilities_actually_exist():
    """The names we forbid are genuine adapter capabilities — the guard is not vacuous."""
    from pdpd.adapters.interface import PlatformAdapter

    assert hasattr(PlatformAdapter, "write_fields")
    assert hasattr(PlatformAdapter, "upload_media")
