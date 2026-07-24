"""OIDC provider seam — the deterministic stub and the config-driven selection (spec 06 §1)."""

from __future__ import annotations

import pytest

from pdpd.auth.oidc import (
    GOOGLE_CLIENT_ID_KEY,
    GOOGLE_CLIENT_SECRET_KEY,
    GoogleOidcProvider,
    OidcConfigurationError,
    OidcProvider,
    StubOidcProvider,
    build_oidc_provider,
    stub_oidc_permitted,
)
from pdpd.config import resolve_config
from pdpd.paths import platform_default_data_dir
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


# --- D-009: the stub must refuse to activate on a production-shaped instance -------------------
def test_stub_permitted_on_test_instance_but_not_production(tmp_path):
    """The guard is keyed off instance config: a throwaway data dir is a test instance (stub OK);
    the platform default is production-shaped (stub refused)."""
    test_config = resolve_config(data_dir=tmp_path / "instance", port=8776)
    prod_config = resolve_config(data_dir=platform_default_data_dir(), port=8776)
    assert stub_oidc_permitted(test_config) is True
    assert stub_oidc_permitted(prod_config) is False


def test_production_config_without_creds_refuses_the_stub(tmp_path):
    """A production-default instance with no credentials fails closed — it never serves the stub.

    **Counterfactual (D-025):** drop the ``stub_oidc_permitted`` guard in ``build_oidc_provider``
    and this returns a ``StubOidcProvider`` instead of raising — the ``raises`` here goes red. The
    ring lives under ``tmp_path`` (no creds), so no real data directory is read or created.
    """
    prod_config = resolve_config(data_dir=platform_default_data_dir(), port=8776)
    ring = DataDirKeyring(tmp_path / "secrets")
    with pytest.raises(OidcConfigurationError):
        build_oidc_provider(prod_config, ring)


def test_production_config_with_creds_still_builds_google(tmp_path):
    """The guard only refuses the *stub*: a production instance carrying real creds is fine."""
    prod_config = resolve_config(data_dir=platform_default_data_dir(), port=8776)
    ring = DataDirKeyring(tmp_path / "secrets")
    ring.set(GOOGLE_CLIENT_ID_KEY, "id-123")
    ring.set(GOOGLE_CLIENT_SECRET_KEY, "secret-456")
    assert isinstance(build_oidc_provider(prod_config, ring), GoogleOidcProvider)
