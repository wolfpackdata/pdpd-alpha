"""Secrets seam (spec 02 §7, spec 08).

The local stand-in for Azure Key Vault: a keyring file under ``<data-dir>/secrets``. It is
**not** a security boundary — it is the data-directory-scoped implementation of the same
:class:`SecretStore` protocol the Key Vault implementation will satisfy in the cloud, so
that "where secrets live" is a config choice, not a code change. Values are obfuscated
(base64), never left as raw plaintext in the JSON, but genuine encryption at rest is the
Key Vault implementation's job (documented deviation for the local seam).
"""

from __future__ import annotations

import base64
import json
import secrets as _secrets
from pathlib import Path
from typing import Protocol, runtime_checkable

KEYRING_FILE = "keyring.json"


@runtime_checkable
class SecretStore(Protocol):
    """A named-secret store."""

    def set(self, key: str, value: str) -> None: ...

    def get(self, key: str) -> str | None: ...

    def delete(self, key: str) -> None: ...

    def get_or_create(self, key: str, factory) -> str: ...


class DataDirKeyring:
    """A :class:`SecretStore` persisted as a single JSON file inside the data directory."""

    def __init__(self, secrets_dir: Path) -> None:
        self.secrets_dir = Path(secrets_dir)
        self.path = self.secrets_dir / KEYRING_FILE

    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, str]) -> None:
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def set(self, key: str, value: str) -> None:
        data = self._load()
        data[key] = base64.b64encode(value.encode("utf-8")).decode("ascii")
        self._save(data)

    def get(self, key: str) -> str | None:
        raw = self._load().get(key)
        if raw is None:
            return None
        return base64.b64decode(raw.encode("ascii")).decode("utf-8")

    def delete(self, key: str) -> None:
        data = self._load()
        if key in data:
            del data[key]
            self._save(data)

    def get_or_create(self, key: str, factory=None) -> str:
        """Return the stored secret, creating it via ``factory`` (default: a random token)."""
        existing = self.get(key)
        if existing is not None:
            return existing
        value = factory() if factory is not None else _secrets.token_urlsafe(32)
        self.set(key, value)
        return value
