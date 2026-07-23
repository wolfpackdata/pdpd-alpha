"""Cloud-ready seams (ADR 0006 / 0009).

Each capability pdpd will eventually take from Azure is expressed here as a Protocol with a
local, data-directory-backed implementation. Moving to Azure Blob Storage, AI Foundry, or
Key Vault must be a *config* change that selects a different implementation — never a code
change at the call sites. :func:`build_seams` is the single selection point.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.config import InstanceConfig
from pdpd.seams.blobstore import BlobStore, FilesystemBlobStore
from pdpd.seams.model_gateway import ModelGateway, ModelResult, StubModelGateway
from pdpd.seams.secrets import DataDirKeyring, SecretStore
from pdpd.sources.fetcher import (
    RecordingMockFetcher,
    SingleFlightRateLimiter,
    SourceFetcher,
)

__all__ = [
    "BlobStore",
    "FilesystemBlobStore",
    "ModelGateway",
    "ModelResult",
    "StubModelGateway",
    "DataDirKeyring",
    "SecretStore",
    "SourceFetcher",
    "Seams",
    "build_seams",
]


@dataclass(frozen=True)
class Seams:
    """The bundle of seam implementations selected for one instance."""

    blobs: BlobStore
    model: ModelGateway
    secrets: SecretStore
    #: The external-source fetch seam (ADR 0004). It lives here, beside the other cloud-swappable
    #: implementations, because the **worker** needs it too: a scheduled watch re-reads a source
    #: outside any HTTP request, so the fetcher cannot live only on ``app.state``. One instance,
    #: one fetcher — the API and the worker share it, and a test that stages a response stages it
    #: for both.
    fetcher: SourceFetcher


def build_seams(config: InstanceConfig) -> Seams:
    """Select seam implementations for ``config``.

    v1.0.0 always selects the local implementations. The Azure move lands here: read a
    backend selector from config and return Azure-backed implementations instead — the
    protocols above are the contract that keeps that a one-file change.
    """
    return Seams(
        blobs=FilesystemBlobStore(config.blobs_dir),
        model=StubModelGateway(),
        secrets=DataDirKeyring(config.secrets_dir),
        # Until go-live there is NO real network egress (standing ruling): the fetch seam is a
        # recording mock, wrapped in the self-rate-limiter so the single-fetch-courtesy throttle
        # sits in the production path. The go-live swap selects a real httpx fetcher here (ADR
        # 0009) with no change above this line. The interval is 0 in this build because the mock
        # performs no I/O — spacing calls would only slow the suite down.
        fetcher=SingleFlightRateLimiter(RecordingMockFetcher(), min_interval_seconds=0.0),
    )
