"""The Terms attestation gate — required, versioned, placeholder-flagged (ADR 0004, #8, #96).

Postgres-free coverage of :mod:`pdpd.sources.attestation`: a missing, unaccepted, or stale-version
attestation is refused with :attr:`ReasonCode.ATTESTATION_REQUIRED`; the current accepted one
passes; and the presented copy is flagged as a placeholder so no surface renders it as settled.
"""

from __future__ import annotations

import pytest

from pdpd.sources.attestation import (
    ATTESTATION_IS_PLACEHOLDER,
    ATTESTATION_VERSION,
    Attestation,
    presented_attestation,
    require_attestation,
)
from pdpd.sources.interface import IngestError, IngestOutcome, ReasonCode

pytestmark = pytest.mark.unit


def test_missing_attestation_is_refused():
    with pytest.raises(IngestError) as exc:
        require_attestation(None)
    assert exc.value.outcome is IngestOutcome.REFUSED
    assert exc.value.reason is ReasonCode.ATTESTATION_REQUIRED


def test_unaccepted_attestation_is_refused():
    with pytest.raises(IngestError) as exc:
        require_attestation(Attestation(accepted=False, version=ATTESTATION_VERSION))
    assert exc.value.reason is ReasonCode.ATTESTATION_REQUIRED


def test_stale_version_is_refused():
    # An old client cannot slip an ingest past a re-worded attestation.
    with pytest.raises(IngestError) as exc:
        require_attestation(Attestation(accepted=True, version="placeholder-2000-01"))
    assert exc.value.reason is ReasonCode.ATTESTATION_REQUIRED


def test_current_accepted_attestation_passes():
    checked = require_attestation(Attestation(accepted=True, version=ATTESTATION_VERSION))
    assert checked.accepted is True
    assert checked.version == ATTESTATION_VERSION


def test_presented_attestation_is_flagged_placeholder():
    presented = presented_attestation()
    assert presented["version"] == ATTESTATION_VERSION
    assert presented["is_placeholder"] is True
    assert ATTESTATION_IS_PLACEHOLDER is True
    # The placeholder marker is visible in the copy itself — no surface can mistake it for final.
    assert "PLACEHOLDER" in presented["text"]
