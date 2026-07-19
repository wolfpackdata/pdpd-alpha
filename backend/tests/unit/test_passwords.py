"""argon2 password hashing round-trip (spec 08 §1)."""

from __future__ import annotations

import pytest

from pdpd.auth.passwords import hash_password, needs_rehash, verify_password

pytestmark = pytest.mark.unit


def test_hash_verifies_and_is_not_plaintext():
    h = hash_password("correct horse battery staple")
    assert h != "correct horse battery staple"
    assert h.startswith("$argon2")  # argon2 encoded hash
    assert verify_password(h, "correct horse battery staple")


def test_wrong_password_fails_without_raising():
    h = hash_password("s3cr3t")
    assert verify_password(h, "not it") is False


def test_salted_hashes_differ_for_same_password():
    assert hash_password("same") != hash_password("same")


def test_verify_tolerates_a_garbage_hash():
    assert verify_password("not-a-real-hash", "whatever") is False


def test_current_hash_does_not_need_rehash():
    assert needs_rehash(hash_password("fresh")) is False
