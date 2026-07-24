"""Google OIDC behind a provider seam (spec 06 §1, ADR 0009).

Mirrors the model-gateway stub pattern (:mod:`pdpd.seams.model_gateway`): one Protocol, a
**deterministic offline stub** selected by default, and the real provider dropped in by
config. :func:`build_oidc_provider` is the single selection point.

Real Google credentials are a **go-live item** — until a client id/secret is configured, an
instance runs the stub, so the whole login flow is exercisable end to end with no network and
no Google account. The real :class:`GoogleOidcProvider` uses **authlib** and satisfies the
same :class:`OidcProvider` protocol, so switching is a config change, never a call-site one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from urllib.parse import urlencode

from pdpd.config import InstanceConfig, is_production_default
from pdpd.seams.secrets import SecretStore

# Secret keys under the data-dir keyring (Key Vault in the cloud) that carry real Google creds.
GOOGLE_CLIENT_ID_KEY = "google_oidc_client_id"
GOOGLE_CLIENT_SECRET_KEY = "google_oidc_client_secret"


class OidcConfigurationError(RuntimeError):
    """A production-shaped instance was brought up without real Google OIDC credentials.

    The stub authenticates anyone who names an email in the authorization code — safe for a
    test/dev instance, catastrophic on a real deployment. This is raised (fail-closed) rather than
    silently serving the stub, so the "before any real deployment, configure real creds" condition
    (D-009) is enforced by construction, not by a runbook step someone can forget.
    """


@dataclass(frozen=True)
class OidcIdentity:
    """The identity a successful OIDC exchange yields: a stable subject and a verified email."""

    subject: str
    email: str


@runtime_checkable
class OidcProvider(Protocol):
    """The single interface every OIDC login passes through."""

    name: str

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        """The URL to send the browser to, carrying the anti-forgery ``state``."""
        ...

    def exchange_code(self, *, code: str, redirect_uri: str) -> OidcIdentity:
        """Exchange an authorization ``code`` for the verified :class:`OidcIdentity`."""
        ...


class StubOidcProvider:
    """A deterministic, offline stand-in for Google — identical input yields identical output.

    The stub interprets the authorization ``code`` directly: a code containing ``@`` is taken
    as the email (so a test can log in as a chosen address); otherwise an email is derived from
    the code's hash. The subject is a stable hash of the resolved email, so the same person
    always maps to the same account — exactly what find-or-create needs.
    """

    name = "google-stub"

    _AUTH_ENDPOINT = "https://oidc.stub.local/authorize"

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        query = urlencode(
            {
                "client_id": "stub",
                "response_type": "code",
                "scope": "openid email",
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return f"{self._AUTH_ENDPOINT}?{query}"

    def exchange_code(self, *, code: str, redirect_uri: str) -> OidcIdentity:
        email = code if "@" in code else f"user-{_digest(code)[:12]}@oidc.stub"
        subject = f"google-stub:{_digest(email)[:32]}"
        return OidcIdentity(subject=subject, email=email)


class GoogleOidcProvider:
    """The real Google provider over **authlib** (constructed only when creds are configured).

    Not exercised in v1.0.0 tests — real Google credentials are a go-live item. It exists so
    the seam is honest: the same protocol, a genuine authorization-code + OIDC id_token flow.
    """

    name = "google"

    _AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
    _CONF_URL = "https://accounts.google.com/.well-known/openid-configuration"

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "response_type": "code",
                "scope": "openid email",
                "redirect_uri": redirect_uri,
                "state": state,
                "access_type": "online",
            }
        )
        return f"{self._AUTH_ENDPOINT}?{query}"

    def exchange_code(self, *, code: str, redirect_uri: str) -> OidcIdentity:  # pragma: no cover
        # Go-live: authlib performs the token exchange and id_token validation against the
        # discovery document, then we read the verified ``sub`` and ``email`` claims.
        from authlib.integrations.requests_client import OAuth2Session
        from authlib.jose import jwt
        from authlib.oidc.core import CodeIDToken

        session = OAuth2Session(self._client_id, self._client_secret, redirect_uri=redirect_uri)
        token = session.fetch_token(
            "https://oauth2.googleapis.com/token", code=code, grant_type="authorization_code"
        )
        claims = jwt.decode(token["id_token"], key=None, claims_cls=CodeIDToken)
        return OidcIdentity(subject=str(claims["sub"]), email=str(claims["email"]))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stub_oidc_permitted(config: InstanceConfig) -> bool:
    """Whether this instance may fall back to the offline stub (D-009).

    Keyed off instance configuration and **on by default**: the stub is permitted on any instance
    that is *not* the platform production default — i.e. every test/dev instance (which runs on a
    throwaway data directory). A production-default instance is refused the stub, so it must carry
    real credentials. This is the same production signal the destructive-reset rail uses
    (:func:`pdpd.config.is_production_default`), so "which instance is production" has one answer.
    """
    return not is_production_default(config)


def build_oidc_provider(config: InstanceConfig, secrets: SecretStore) -> OidcProvider:
    """Select the OIDC provider for ``config``: real Google if creds exist, else the guarded stub.

    Dropping real creds into the keyring (or Key Vault) selects :class:`GoogleOidcProvider` — the
    model-gateway pattern, applied to auth. With **no** creds the stub is served *only* on a
    non-production instance (:func:`stub_oidc_permitted`); a production-shaped instance with no
    creds raises :class:`OidcConfigurationError` instead of silently serving a provider that would
    authenticate anyone (D-009). The guard is on by default and cannot be reached past by a
    production config.
    """
    client_id = secrets.get(GOOGLE_CLIENT_ID_KEY)
    client_secret = secrets.get(GOOGLE_CLIENT_SECRET_KEY)
    if client_id and client_secret:
        return GoogleOidcProvider(client_id, client_secret)
    if not stub_oidc_permitted(config):
        raise OidcConfigurationError(
            "refusing to serve the offline OIDC stub on a production-default instance: configure "
            f"real Google credentials ({GOOGLE_CLIENT_ID_KEY!r}/{GOOGLE_CLIENT_SECRET_KEY!r}) in "
            "the keyring (Key Vault in the cloud) before deploying"
        )
    return StubOidcProvider()
