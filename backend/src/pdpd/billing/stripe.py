"""The payment seam — Stripe, **test mode only** until the go-live batch (planning 05 §1).

Two things live behind this seam, and only two, because they are the only two that touch money:

1. **Creating a checkout session** — pdpd asks the provider for a hosted page and records the
   session id it gets back. :class:`PaymentGateway` is the protocol;
   :class:`StripeTestModeGateway` is the implementation, and :class:`StubPaymentGateway` is what
   the suite and the local instance run so no test ever needs a network or a key.
2. **Verifying an inbound webhook** — :func:`verify_signature` implements Stripe's own scheme
   (``Stripe-Signature: t=<unix>,v1=<hex hmac>`` over ``"<t>.<raw body>"``, HMAC-SHA256 with the
   endpoint's signing secret) with a **constant-time** comparison and a replay window. It is
   implemented here rather than pulled from the SDK for one reason: the verification is the
   authentication for an unauthenticated endpoint that adds credit to a merchant's balance, and a
   property that load-bearing gets a test that watches it fail.

**Test mode is enforced, not assumed.** :func:`assert_test_mode` refuses any key that is not an
``sk_test_`` / ``rk_test_`` key, and refuses an event whose ``livemode`` is true. The standing
constraint for this milestone is *no live keys*; a constraint that is only in a document is a
constraint that ships broken, so it is a raise.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

__all__ = [
    "PROVIDER",
    "SIGNATURE_HEADER",
    "DEFAULT_TOLERANCE_SECONDS",
    "LiveModeRefused",
    "SignatureInvalid",
    "CheckoutSession",
    "PaymentGateway",
    "StubPaymentGateway",
    "StripeTestModeGateway",
    "assert_test_mode",
    "sign_payload",
    "verify_signature",
]

PROVIDER = "stripe"
SIGNATURE_HEADER = "Stripe-Signature"

#: How far a delivery's timestamp may be from now before it is refused as a replay. Stripe's own
#: recommended default; a signature that is valid forever is a signature a captured request can
#: reuse forever.
DEFAULT_TOLERANCE_SECONDS = 300

#: Key prefixes that are unambiguously test-mode. Anything else is refused.
_TEST_KEY_PREFIXES = ("sk_test_", "rk_test_", "pk_test_")


class LiveModeRefused(RuntimeError):
    """A live key or a live-mode event reached the seam. Refused — this milestone is test-only."""


class SignatureInvalid(ValueError):
    """A webhook delivery whose signature did not verify. The caller answers 401 and stores none."""


def assert_test_mode(*, api_key: str | None = None, livemode: bool | None = None) -> None:
    """Refuse anything that is not test mode (standing constraint until the go-live batch).

    Both halves are checked because they fail differently: a live *key* would have pdpd charging
    real cards, and a live *event* would have pdpd crediting a balance from a payment it was never
    configured to take. Neither is a thing to discover in production.
    """
    if api_key is not None and not api_key.startswith(_TEST_KEY_PREFIXES):
        raise LiveModeRefused(
            "pdpd is configured for Stripe TEST MODE only — this key is not a test key. "
            "Live keys land with the go-live batch, not before."
        )
    if livemode:
        raise LiveModeRefused(
            "this webhook delivery is a live-mode event; pdpd is in test mode and will not "
            "credit a balance from it"
        )


@dataclass(frozen=True)
class CheckoutSession:
    """What a gateway hands back: the session's id and the page to send the merchant to."""

    session_id: str
    url: str
    livemode: bool = False


@runtime_checkable
class PaymentGateway(Protocol):
    """Create a hosted checkout for a credit pre-buy."""

    def create_checkout_session(
        self, *, store_id: uuid.UUID, amount_micros: int, credit_micros: int, memo: str
    ) -> CheckoutSession: ...


class StubPaymentGateway:
    """The local stand-in: mints a deterministic-shaped session id, talks to nothing.

    This is what the suite and a local instance run. It is *not* a mock of Stripe's behaviour —
    it makes no claims about what Stripe would do; it only provides the one value pdpd stores (a
    session id) so the rest of the flow (the purchase row, the webhook, the ledger entry) can be
    exercised end to end without a network or a key.
    """

    def __init__(self, prefix: str = "cs_test_") -> None:
        self.prefix = prefix
        self.sessions: list[CheckoutSession] = []

    def create_checkout_session(
        self, *, store_id: uuid.UUID, amount_micros: int, credit_micros: int, memo: str
    ) -> CheckoutSession:
        session = CheckoutSession(
            session_id=f"{self.prefix}{secrets.token_hex(12)}",
            url=f"https://checkout.stripe.test/pay/{store_id}",
            livemode=False,
        )
        self.sessions.append(session)
        return session


class StripeTestModeGateway:
    """The real gateway, pinned to test mode. The key is refused at construction if it is live.

    Deliberately thin: it holds the key and asserts the constraint. The HTTP call to Stripe lands
    with the go-live batch — until then a pdpd instance runs :class:`StubPaymentGateway`, and the
    thing that matters (that a live key cannot be configured by accident) is already enforced.
    """

    def __init__(self, api_key: str) -> None:
        assert_test_mode(api_key=api_key)
        self._api_key = api_key

    def create_checkout_session(
        self, *, store_id: uuid.UUID, amount_micros: int, credit_micros: int, memo: str
    ) -> CheckoutSession:  # pragma: no cover - the network call is the go-live batch
        raise NotImplementedError(
            "the live Stripe checkout call lands with the go-live batch; pdpd runs the stub "
            "gateway until then"
        )


def sign_payload(payload: bytes, secret: str, *, timestamp: int | None = None) -> str:
    """Build a ``Stripe-Signature`` header value for ``payload`` — the sender's half.

    Used by the suite to produce genuine deliveries (so the verification test proves verification
    rather than proving a fixture), and by anyone reproducing a delivery by hand.
    """
    ts = int(time.time()) if timestamp is None else timestamp
    signed = f"{ts}.".encode() + payload
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def verify_signature(
    payload: bytes,
    header: str | None,
    secret: str,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now: int | None = None,
) -> int:
    """Verify a delivery. Returns the signed timestamp; raises :class:`SignatureInvalid`.

    Three ways a delivery is refused, and each matters on its own:

    * the header is missing or malformed — nothing to verify;
    * **no** ``v1`` digest matches the HMAC of ``"<t>.<body>"`` under the endpoint secret — the
      comparison is :func:`hmac.compare_digest`, so a wrong signature takes the same time to
      reject as a nearly-right one;
    * the timestamp is outside the tolerance window — a captured delivery replayed tomorrow has a
      perfectly valid signature and must still be refused.
    """
    if not header:
        raise SignatureInvalid("missing signature header")
    parts: dict[str, list[str]] = {}
    for chunk in header.split(","):
        key, _, value = chunk.strip().partition("=")
        if key and value:
            parts.setdefault(key, []).append(value)
    raw_ts = parts.get("t", [None])[0]
    signatures = parts.get("v1", [])
    if raw_ts is None or not signatures:
        raise SignatureInvalid("signature header has no timestamp or no v1 signature")
    try:
        timestamp = int(raw_ts)
    except ValueError as exc:
        raise SignatureInvalid("signature timestamp is not an integer") from exc

    expected = hmac.new(
        secret.encode("utf-8"), f"{timestamp}.".encode() + payload, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise SignatureInvalid("signature does not match the payload")

    current = int(time.time()) if now is None else now
    if abs(current - timestamp) > tolerance_seconds:
        raise SignatureInvalid(
            f"signature timestamp is outside the {tolerance_seconds}s tolerance window"
        )
    return timestamp
