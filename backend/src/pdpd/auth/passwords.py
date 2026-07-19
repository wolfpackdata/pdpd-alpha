"""Password hashing — argon2 (spec 08 §1, ADR 0009).

argon2id via :mod:`argon2` (argon2-cffi). The hash string carries its own parameters, so a
future cost bump is transparent: :func:`needs_rehash` tells the caller when to re-hash on the
next successful login.

**Passwords are never logged.** Nothing in this module — or anything that calls it — writes a
plaintext password or a hash to a log. The only outputs are the opaque hash string and a
boolean verdict.
"""

from __future__ import annotations

from argon2 import PasswordHasher

# One shared hasher — argon2-cffi's defaults are a sensible argon2id configuration. M7 may
# tune the cost parameters behind the same interface without touching call sites.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return an argon2id hash string (salt + parameters embedded) for ``password``."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """True iff ``password`` matches ``password_hash``. Never raises on a bad password."""
    try:
        return _hasher.verify(password_hash, password)
    except Exception:  # noqa: BLE001 — a mismatch or malformed hash is simply "not a match"
        return False


def needs_rehash(password_hash: str) -> bool:
    """True iff ``password_hash`` was made with older/weaker parameters and should be upgraded."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except Exception:  # noqa: BLE001 — treat an unreadable hash as "leave it alone"
        return False
