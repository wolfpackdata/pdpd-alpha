"""The Terms attestation gate — required before *any* ingest (ADR 0004, issue #96, #8).

Before pdpd reads one byte of an external source, the user must **attest** they may legally use
it. That attestation is the legal hedge (with the mandatory verified-store sign-in): it moves the
representation-of-rights onto the user, which is the whole posture ADR 0004 rests on. So this gate
runs *first* in :mod:`pdpd.sources.ingest` — ahead of the blocklist, the no-crawl check, any fetch,
and any parse. No attestation → :class:`~pdpd.sources.interface.IngestError` with
:attr:`ReasonCode.ATTESTATION_REQUIRED`, and nothing is fetched or parsed.

**The copy is a placeholder pending counsel (#8).** :data:`ATTESTATION_PLACEHOLDER_TEXT` is a
build-1 stand-in, and :data:`ATTESTATION_IS_PLACEHOLDER` flags it as such wherever it is served —
so no UI ever renders it as settled legal language, and no test asserts final wording. The user
submits a version *id* and an explicit boolean; pdpd records both as provenance on the source row.
Per D-023 the server never ships the sentence as merchant copy: the client renders the
counsel-approved text keyed by :data:`ATTESTATION_VERSION` once it exists.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.sources.interface import IngestError, IngestOutcome, ReasonCode

#: The attestation version the current build presents. A counsel-approved rewrite (#8) bumps this;
#: the source row stores the version the user agreed to, so a later audit knows exactly which text
#: they accepted. Prefixed ``placeholder-`` on purpose: it is not a final version string.
ATTESTATION_VERSION = "placeholder-2026-07"

#: ``True`` until counsel finalizes the language (#8). Served alongside the copy so no surface
#: renders the placeholder as decided legal text (the honesty rule, applied to legal wording).
ATTESTATION_IS_PLACEHOLDER = True

#: Build-1 placeholder attestation copy. **Not legal advice, not final** — pending counsel (#8).
#: Invent-no-final-wording: this is a plain summary of the representation ADR 0004 requires, marked
#: placeholder, never a drafted indemnity. The client authors what it actually shows the merchant.
ATTESTATION_PLACEHOLDER_TEXT = (
    "[PLACEHOLDER — pending legal review, #8] "
    "I represent that I have the right to use this source with pdpd, that I am not providing it in "
    "violation of any agreement or law, and that pdpd may read the material I have supplied to "
    "assist me with my own product pages."
)


@dataclass(frozen=True)
class Attestation:
    """A user's Terms attestation for one ingest — the recorded consent (ADR 0004).

    ``accepted`` must be ``True`` and ``version`` must match the version pdpd presented; a stale or
    unchecked attestation is refused exactly like a missing one, so an old client cannot slip an
    ingest past a re-worded attestation. ``user_id``/``at`` are stamped by the router from the
    session, not trusted from the client.
    """

    accepted: bool
    version: str


def presented_attestation() -> dict[str, object]:
    """The attestation to *present* at the connect surface — copy, version, placeholder flag.

    A single serializer so every surface shows the same thing and the placeholder flag can never be
    dropped on the way to a UI. Merchant copy is authored client-side (D-023); this hands over the
    version + flag + the placeholder text plainly labeled as such.
    """
    return {
        "version": ATTESTATION_VERSION,
        "is_placeholder": ATTESTATION_IS_PLACEHOLDER,
        "text": ATTESTATION_PLACEHOLDER_TEXT,
    }


def require_attestation(attestation: Attestation | None) -> Attestation:
    """Return the attestation if valid, else raise the pre-fetch refusal — the first gate.

    Valid means: present, ``accepted is True``, and ``version == ATTESTATION_VERSION`` (the exact
    text the user saw). Any failure is one refusal code — :attr:`ReasonCode.ATTESTATION_REQUIRED` —
    because the merchant-facing remedy is identical ("accept the current terms"); the ``detail``
    distinguishes the cases for logs only. **No fetch, no parse happens before this returns.**
    """
    if attestation is None or not attestation.accepted:
        raise IngestError(
            IngestOutcome.REFUSED,
            ReasonCode.ATTESTATION_REQUIRED,
            detail="ingest requires an accepted Terms attestation (ADR 0004)",
        )
    if attestation.version != ATTESTATION_VERSION:
        raise IngestError(
            IngestOutcome.REFUSED,
            ReasonCode.ATTESTATION_REQUIRED,
            detail=(
                f"attestation version {attestation.version!r} is stale "
                f"(current {ATTESTATION_VERSION!r}) — re-accept the current terms"
            ),
        )
    return attestation


__all__ = [
    "ATTESTATION_VERSION",
    "ATTESTATION_IS_PLACEHOLDER",
    "ATTESTATION_PLACEHOLDER_TEXT",
    "Attestation",
    "presented_attestation",
    "require_attestation",
]
