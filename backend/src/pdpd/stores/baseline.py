"""Baseline capture from the live storefront — the pristine original, taken once (issue #55).

:func:`pdpd.stores.versions.capture_baseline` is the pure, adapter-free half: given the pristine
field payloads it appends exactly one ``kind=baseline`` row per PDP, ever. **This** module is the
half that knows where those payloads come from — a read of the live product — and is therefore
deliberately kept out of the editor's sandboxed import closure (the editor may never obtain an
adapter; see ``tests/unit/test_editor_sandbox.py``).

Why it matters more than it looks: the pristine original is **irreplaceable**. The moment pdpd
writes a mapped field to the storefront, the platform's copy of what was there before is gone.
So the baseline is captured *before anything publishes* — :func:`ensure_baseline` is invoked on
every publish path as its own precondition (paid and free alike, FR-7's dependency on every
tier), and by the first-edit hydration endpoint that pulls a never-touched page into pdpd.

It is safe to call on every path because capture is idempotent at the database layer: the second
and thousandth calls are a single indexed lookup that finds the existing row.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import NormalizedProduct, PdpField
from pdpd.db.models.catalog import Pdp
from pdpd.db.version_store import BODY_FIELD
from pdpd.seams.blobstore import BlobStore
from pdpd.stores import mapping as mapping_service
from pdpd.stores.versions import BaselineCapture, baseline_for, capture_baseline, has_baseline

__all__ = [
    "PdpNotFoundError",
    "pristine_fields",
    "ensure_baseline",
    "ensure_baseline_for_product",
]


class PdpNotFoundError(Exception):
    """The PDP does not exist in this store."""


def pristine_fields(product: NormalizedProduct, mapped: dict[str, str]) -> dict:
    """The pristine payloads for the store's **mapped** fields, read off the live product.

    Only mapped fields are captured, for the same reason only mapped fields are ever written: no
    row in ``field_mapping`` means pdpd does not read or write that field, no defaults, ever
    (spec 03 §2, R7 Q15). The one exception is the description — the body is the thing a baseline
    exists to preserve, and it is always captured when the read exposes it, so that a store which
    maps the description later still has its original.

    Values the normalized read does not expose (a metafield's current contents, D-016) are simply
    absent; a baseline records what pdpd could actually see, never a guess.
    """
    fields: dict[str, object] = {}
    body = product.description_html or ""

    for pdp_field in mapped:
        if pdp_field == PdpField.DESCRIPTION:
            fields[BODY_FIELD] = body
        elif pdp_field == PdpField.SEO_DESCRIPTION and product.seo_description is not None:
            fields[str(PdpField.SEO_DESCRIPTION)] = product.seo_description
        elif pdp_field == PdpField.TAGS:
            fields[str(PdpField.TAGS)] = list(product.tags)

    # The body is what the baseline is *for* — keep it even when the description is unmapped.
    if BODY_FIELD not in fields and body:
        fields[BODY_FIELD] = body
    return fields


def ensure_baseline_for_product(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    product: NormalizedProduct,
    blobs: BlobStore,
    user_id: uuid.UUID | None = None,
) -> BaselineCapture:
    """Capture the baseline from an **already-read** product (no second platform call).

    The publish paths pre-read the whole live page as step 1 of the write-back sequence; they
    hand that read straight here rather than paying for another round trip.
    """
    mapped = mapping_service.effective_mappings(db, store_id)
    return capture_baseline(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        fields=pristine_fields(product, mapped),
        blobs=blobs,
        user_id=user_id,
    )


def ensure_baseline(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    user_id: uuid.UUID | None = None,
) -> BaselineCapture:
    """Ensure this PDP's pristine original is captured, reading the live product only if needed.

    The fast path — a baseline already exists — costs one indexed lookup and **no platform call**,
    which is what makes this cheap enough to sit in front of every edit and publish path.
    """
    existing = baseline_for(db, store_id=store_id, pdp_id=pdp_id)
    if existing is not None:
        return BaselineCapture(version=existing, created=False)

    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise PdpNotFoundError(f"no PDP {pdp_id} in this store")

    product = adapter.read_product(pdp.platform_product_id)
    return ensure_baseline_for_product(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        product=product,
        blobs=blobs,
        user_id=user_id,
    )


def baseline_missing(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> bool:
    """True when this PDP has never had its pristine original captured."""
    return not has_baseline(db, store_id=store_id, pdp_id=pdp_id)
