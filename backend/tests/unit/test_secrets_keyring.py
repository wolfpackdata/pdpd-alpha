"""Encryption at rest for the secrets seam (D-007).

The keyring seals every value with AES-256-GCM under a key resolved from instance configuration —
not the old base64 obfuscation. These pin the three guarantees the hardening advertises, each with
a counterfactual (D-025):

* **Sealed, not obfuscated.** Neither the plaintext nor its base64 survives in the keyring file.
  Counterfactual: base64-only storage puts ``b64(value)`` right in the file — this goes red.
* **Tamper-evident.** Flipping a byte of a sealed value is *detected* on read (GCM integrity),
  raising rather than returning garbage. Counterfactual: a non-authenticated cipher returns
  corrupted bytes silently — the ``raises`` fails.
* **Genuine at-rest under the environment key.** With ``PDPD_SECRETS_KEY`` set, the sealing key is
  never written to the data directory, so a reader without that env secret cannot open the keyring.
  Counterfactual: storing the key in the data dir (the sidecar path) lets that same reader open it.
"""

from __future__ import annotations

import base64
import json

import pytest

from pdpd.seams.secrets import (
    KEYRING_FILE,
    MASTER_KEY_FILE,
    SECRETS_KEY_ENV,
    DataDirKeyring,
    KeyringError,
)

pytestmark = pytest.mark.unit


def _keyring_bytes(secrets_dir) -> bytes:
    return (secrets_dir / KEYRING_FILE).read_bytes()


def test_value_is_sealed_not_plaintext_or_base64(tmp_path):
    secrets = tmp_path / "secrets"
    ring = DataDirKeyring(secrets)
    ring.set("api_token", "super-secret-value-123")
    assert ring.get("api_token") == "super-secret-value-123"

    blob = _keyring_bytes(secrets)
    # The plaintext is absent...
    assert b"super-secret-value-123" not in blob
    # ...and so is its base64 encoding (the old obfuscation would have leaked exactly this).
    b64 = base64.b64encode(b"super-secret-value-123")
    assert b64 not in blob


def test_tampering_with_a_sealed_value_is_detected(tmp_path):
    secrets = tmp_path / "secrets"
    ring = DataDirKeyring(secrets)
    ring.set("pw", "hunter2-the-password")

    # Corrupt one sealed byte on disk.
    path = secrets / KEYRING_FILE
    envelope = json.loads(path.read_text(encoding="utf-8"))
    sealed = base64.b64decode(envelope["values"]["pw"].encode("ascii"))
    tampered = bytearray(sealed)
    tampered[-1] ^= 0x01  # flip a bit of the GCM tag
    envelope["values"]["pw"] = base64.b64encode(bytes(tampered)).decode("ascii")
    path.write_text(json.dumps(envelope), encoding="utf-8")

    with pytest.raises(KeyringError):
        DataDirKeyring(secrets).get("pw")


def test_a_sealed_value_cannot_be_replayed_into_another_slot(tmp_path):
    """The secret's name is bound in as AAD, so a blob lifted into another key fails to open."""
    secrets = tmp_path / "secrets"
    ring = DataDirKeyring(secrets)
    ring.set("client_secret", "AAA-the-real-secret")
    ring.set("decoy", "some-decoy")

    path = secrets / KEYRING_FILE
    envelope = json.loads(path.read_text(encoding="utf-8"))
    # Move the sealed client_secret blob under the decoy's slot.
    envelope["values"]["decoy"] = envelope["values"]["client_secret"]
    path.write_text(json.dumps(envelope), encoding="utf-8")

    with pytest.raises(KeyringError):
        DataDirKeyring(secrets).get("decoy")


def test_environment_key_keeps_the_sealing_key_off_disk(tmp_path, monkeypatch):
    monkeypatch.setenv(SECRETS_KEY_ENV, "an-operator-held-master-passphrase")
    secrets = tmp_path / "secrets"
    ring = DataDirKeyring(secrets)
    ring.set("vault_item", "protected-under-env-key")
    assert ring.get("vault_item") == "protected-under-env-key"

    # The env-key path never writes a sidecar key into the data directory...
    assert not (secrets / MASTER_KEY_FILE).exists()
    # ...and the passphrase itself is nowhere in the data directory.
    for child in secrets.iterdir():
        assert b"an-operator-held-master-passphrase" not in child.read_bytes()

    # A reader without the env secret cannot open it (proves the key is not in the data dir).
    monkeypatch.delenv(SECRETS_KEY_ENV, raising=False)
    with pytest.raises(KeyringError):
        DataDirKeyring(secrets).get("vault_item")


def test_environment_key_roundtrips_across_fresh_instances(tmp_path, monkeypatch):
    """The same env key opens a keyring written by a different process/object (scrypt is stable)."""
    monkeypatch.setenv(SECRETS_KEY_ENV, "stable-master")
    secrets = tmp_path / "secrets"
    DataDirKeyring(secrets).set("k", "v-under-env")
    # A brand-new object (no cached key) with the same env secret opens it.
    assert DataDirKeyring(secrets).get("k") == "v-under-env"
