"""OIDC provider seam — the deterministic stub and the config-driven selection (spec 06 §1)."""

from __future__ import annotations

import pytest

from pdpd.auth.oidc import (
    GOOGLE_CLIENT_ID_KEY,
    GOOGLE_CLIENT_SECRET_KEY,
    GoogleOidcProvider,
    OidcProvider,
    StubOidcProvider,
    build_oidc_provider,
)
from pdpd.config import resolve_config
from pdpd.seams.secrets import DataDirKeyring

pytestmark = pytest.mark.unit


def test_stub_satisfies_the_protocol():
    assert isinstance(StubOidcProvider(), OidcProvider)


def test_authorization_url_carries_state():
    url = StubOidcProvider().authorization_url(state="xyz", redirect_uri="http://x/cb")
    assert "state=xyz" in url
    assert "redirect_uri=" in url


def test_exchange_is_deterministic_round_trip():
    stub = StubOidcProvider()
    a = stub.exchange_code(code="alice@example.com", redirect_uri="http://x/cb")
    b = stub.exchange_code(code="alice@example.com", redirect_uri="http://x/cb")
    assert a == b  # identical code -> identical identity
    assert a.email == "alice@example.com"
    assert a.subject.startswith("google-stub:")


def test_different_codes_yield_different_subjects():
    stub = StubOidcProvider()
    one = stub.exchange_code(code="a@example.com", redirect_uri="http://x/cb")
    two = stub.exchange_code(code="b@example.com", redirect_uri="http://x/cb")
    assert one.subject != two.subject


def test_build_selects_stub_without_credentials(tmp_path):
    config = resolve_config(data_dir=tmp_path / "d", port=8776)
    ring = DataDirKeyring(tmp_path / "secrets")
    assert isinstance(build_oidc_provider(config, ring), StubOidcProvider)


def test_build_selects_google_when_credentials_present(tmp_path):
    config = resolve_config(data_dir=tmp_path / "d", port=8776)
    ring = DataDirKeyring(tmp_path / "secrets")
    ring.set(GOOGLE_CLIENT_ID_KEY, "id-123")
    ring.set(GOOGLE_CLIENT_SECRET_KEY, "secret-456")
    provider = build_oidc_provider(config, ring)
    assert isinstance(provider, GoogleOidcProvider)
    # The real provider still builds a well-formed authorize URL (no network needed).
    url = provider.authorization_url(state="s", redirect_uri="http://x/cb")
    assert "accounts.google.com" in url and "client_id=id-123" in url
