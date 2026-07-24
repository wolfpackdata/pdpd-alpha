"""Secrets seam (spec 02 §7, spec 08).

The local stand-in for Azure Key Vault: a keyring file under ``<data-dir>/secrets``. It is the
data-directory-scoped implementation of the same :class:`SecretStore` protocol the Key Vault
implementation will satisfy in the cloud, so that "where secrets live" is a config choice, not a
code change.

**Encryption at rest (D-007).** Values are sealed with **AES-256-GCM** — authenticated encryption,
so a tampered keyring file is *detected* on read, not silently trusted — under a key resolved from
instance configuration. The sealing key comes from one of two sources, in order:

* ``PDPD_SECRETS_KEY`` in the environment (the operator/Key-Vault-injected path). The key is
  derived from it with **scrypt** over a per-file random salt, and the key material itself is
  **never written to the data directory**. This is genuine encryption at rest: an attacker who
  reads the whole data directory still cannot open the keyring without the externally-held secret.
* Otherwise, a per-instance random key persisted in a ``0600`` sidecar (``keyring.key``) beside the
  keyring. Be honest about what this buys (D-024): the key lives *next to* the ciphertext, so it
  protects against **incidental exposure of the keyring file alone** (a stray log line, a partial
  backup, a support bundle that omits the sidecar) and gives integrity/tamper-detection — it is
  **not** a boundary against an attacker who already holds the entire data directory. That boundary
  is the cloud Key Vault's job, and this seam exists precisely so that swap is a config change.

Nothing here claims a protection it does not deliver: the strong posture is opt-in via the
environment key; the default local posture is documented as obfuscation-plus-integrity.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets as _secrets
from pathlib import Path
from typing import Protocol, runtime_checkable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEYRING_FILE = "keyring.json"
#: The 0600 sidecar holding the per-instance random sealing key when no external key is configured.
MASTER_KEY_FILE = "keyring.key"
#: The environment variable an operator (or Key Vault injection) sets to hold the sealing secret
#: outside the data directory — the genuine-encryption-at-rest path.
SECRETS_KEY_ENV = "PDPD_SECRETS_KEY"

#: Binary-mode flag for :func:`os.open`. On Windows a fd opened without it is in **text mode**, so
#: ``os.write`` translates every ``0x0A`` byte to ``0x0D 0x0A`` — which silently corrupts the random
#: binary sidecar key (a key that happens to contain a newline byte is written one-or-more bytes too
#: long, so the next boot reads a wrong-length file, regenerates the key, and can no longer open the
#: keyring). Absent on POSIX, where it is ``0`` and a no-op.
_O_BINARY = getattr(os, "O_BINARY", 0)

#: On-disk envelope version, so the format can evolve without misreading an old file.
_ENVELOPE_VERSION = 1
_NONCE_BYTES = 12  # AES-GCM standard nonce width
_KEY_BYTES = 32  # AES-256
_SALT_BYTES = 16
# scrypt work factors — interactive-grade; the KDF only runs on the environment-key path.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


class KeyringError(RuntimeError):
    """The keyring file could not be opened — most importantly, its integrity check failed."""


@runtime_checkable
class SecretStore(Protocol):
    """A named-secret store."""

    def set(self, key: str, value: str) -> None: ...

    def get(self, key: str) -> str | None: ...

    def delete(self, key: str) -> None: ...

    def get_or_create(self, key: str, factory) -> str: ...


class DataDirKeyring:
    """A :class:`SecretStore` persisted as a single AES-256-GCM-sealed JSON file in the data dir."""

    def __init__(self, secrets_dir: Path) -> None:
        self.secrets_dir = Path(secrets_dir)
        self.path = self.secrets_dir / KEYRING_FILE
        self.master_key_path = self.secrets_dir / MASTER_KEY_FILE
        # Cache the derived sealing key per salt so the KDF (env path) runs at most once per salt.
        self._cached_key: tuple[bytes, bytes] | None = None

    # --- envelope I/O -----------------------------------------------------------------
    def _read_envelope(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or "values" not in data or "salt" not in data:
            return {}
        return data

    def _write_envelope(self, salt: bytes, values: dict[str, str]) -> None:
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        envelope = {
            "version": _ENVELOPE_VERSION,
            "kdf": "scrypt" if self._env_key_material() is not None else "sidecar",
            "salt": base64.b64encode(salt).decode("ascii"),
            "values": values,
        }
        self.path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")

    # --- sealing-key resolution -------------------------------------------------------
    def _env_key_material(self) -> str | None:
        material = os.environ.get(SECRETS_KEY_ENV)
        return material if material else None

    def _sidecar_key(self) -> bytes:
        """The per-instance random sealing key, created 0600 on first use (obfuscation path)."""
        try:
            raw = self.master_key_path.read_bytes()
            if len(raw) == _KEY_BYTES:
                return raw
        except OSError:
            pass
        key = _secrets.token_bytes(_KEY_BYTES)
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        # Write in **binary** mode (``_O_BINARY``) and with owner-only permission where the OS
        # honours it (POSIX). Binary is not optional: without it Windows text mode inflates any
        # ``0x0A`` byte in the key to ``0x0D 0x0A``, so the file is written a wrong length and the
        # next boot cannot open the keyring (the reboot ``InvalidTag`` race). On Windows the 0o600
        # mode is advisory and the data-directory ACL is the control — see the module docstring.
        fd = os.open(self.master_key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _O_BINARY, 0o600)
        try:
            os.write(fd, key)
        finally:
            os.close(fd)
        try:
            os.chmod(self.master_key_path, 0o600)
        except OSError:
            pass
        return key

    def _sealing_key(self, salt: bytes) -> bytes:
        """The 32-byte AES key for this keyring, derived from the resolved source over ``salt``."""
        if self._cached_key is not None and self._cached_key[0] == salt:
            return self._cached_key[1]
        material = self._env_key_material()
        if material is not None:
            key = hashlib.scrypt(
                material.encode("utf-8"),
                salt=salt,
                n=_SCRYPT_N,
                r=_SCRYPT_R,
                p=_SCRYPT_P,
                dklen=_KEY_BYTES,
                maxmem=64 * 1024 * 1024,
            )
        else:
            key = self._sidecar_key()
        self._cached_key = (salt, key)
        return key

    def _current_salt(self, envelope: dict) -> bytes:
        raw = envelope.get("salt")
        if isinstance(raw, str):
            try:
                return base64.b64decode(raw.encode("ascii"))
            except (ValueError, TypeError):
                pass
        return _secrets.token_bytes(_SALT_BYTES)

    # --- seal / open ------------------------------------------------------------------
    def _seal(self, key: bytes, name: str, value: str) -> str:
        nonce = _secrets.token_bytes(_NONCE_BYTES)
        # The secret's name is bound in as associated data, so a value cannot be lifted from one
        # slot and replayed into another without the integrity check failing.
        ct = AESGCM(key).encrypt(nonce, value.encode("utf-8"), name.encode("utf-8"))
        return base64.b64encode(nonce + ct).decode("ascii")

    def _open(self, key: bytes, name: str, blob: str) -> str:
        try:
            raw = base64.b64decode(blob.encode("ascii"))
            nonce, ct = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
            return AESGCM(key).decrypt(nonce, ct, name.encode("utf-8")).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise KeyringError(
                f"keyring entry {name!r} failed its integrity/decryption check — the file may be "
                "tampered with, or the sealing key does not match this data directory"
            ) from exc

    # --- SecretStore protocol ---------------------------------------------------------
    def set(self, key: str, value: str) -> None:
        envelope = self._read_envelope()
        salt = self._current_salt(envelope)
        sealing_key = self._sealing_key(salt)
        values = dict(envelope.get("values", {}))
        values[key] = self._seal(sealing_key, key, value)
        self._write_envelope(salt, values)

    def get(self, key: str) -> str | None:
        envelope = self._read_envelope()
        blob = envelope.get("values", {}).get(key)
        if blob is None:
            return None
        salt = self._current_salt(envelope)
        return self._open(self._sealing_key(salt), key, blob)

    def delete(self, key: str) -> None:
        envelope = self._read_envelope()
        values = dict(envelope.get("values", {}))
        if key in values:
            del values[key]
            self._write_envelope(self._current_salt(envelope), values)

    def get_or_create(self, key: str, factory=None) -> str:
        """Return the stored secret, creating it via ``factory`` (default: a random token)."""
        existing = self.get(key)
        if existing is not None:
            return existing
        value = factory() if factory is not None else _secrets.token_urlsafe(32)
        self.set(key, value)
        return value
