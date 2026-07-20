"""The free clipboard publish path (spec 01 §8b; design 04 §B5) — the user is the mechanism.

pdpd writes nothing to the store here. It runs the safety check, says what it found **as a
warning**, hands over the platform-correct clipboard package, and then — only when the merchant
comes back and says they pasted — reads the live public page and checks whether the change is
actually there.

Three properties this module exists to hold:

1. **The safety check is a warning, never a gate.** A hard fail on the free path still hands over
   the clipboard package: pdpd cannot refuse a publish it is not performing (spec 01 §6). The
   findings are shown *first*, before the copy, so the merchant chooses knowingly.
2. **Only a verified paste reaches history.** A version row (``kind=published``,
   ``provenance=verified_paste``) commits if and only if containment finds the description on the
   merchant's own live page. Never checked, or checked and not found → nothing commits; the work
   stays a draft PDP under §4's rules. No tracking, no ROI, no guessing.
3. **Failure is honest.** "We couldn't find your new description on the page" is the message when
   that is what happened — never a shrug, never a false success, and never conflated with the
   distinct *we can't verify this page at all* (headless) case.

Containment job 2 (spec 01 §7) is the verification primitive; the free path is its wiring.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.clipboard import (
    CHECK_LABEL,
    GREYED_HEADLINE,
    KEEP_WORKING_LABEL,
    ClipboardPackage,
    build_clipboard_package,
    editor_for,
)
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import Store
from pdpd.db.models.versions import PdpVersion
from pdpd.db.version_store import content_hash, maybe_spill
from pdpd.judge import (
    DEFAULT_CONFIG,
    Verdict,
    build_report,
    is_headless,
    judge_tier1,
    text_containment,
)
from pdpd.judge.report import PreservationReport
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores import judge as judge_service
from pdpd.stores import mapping as mapping_service
from pdpd.stores import publish as publish_service
from pdpd.stores.judge_tier2 import escalate_and_classify
from pdpd.stores.usage import record_usage_event

__all__ = [
    "VERIFIED",
    "NOT_FOUND_ON_PAGE",
    "PAGE_UNREADABLE",
    "CANNOT_VERIFY",
    "FreePublishError",
    "NothingToCopyError",
    "PdpNotFoundError",
    "FreePreparation",
    "FreeVerification",
    "prepare_clipboard",
    "verify_paste",
]

# --- verification outcomes -------------------------------------------------------------------
#: The paste landed: the description is on the live page. The only outcome that commits a version.
VERIFIED = "verified"
#: The page read fine and the description simply is not on it — the honest miss.
NOT_FOUND_ON_PAGE = "not_found_on_page"
#: The public page could not be read at all (no URL, or a non-200 response).
PAGE_UNREADABLE = "page_unreadable"
#: A client-rendered storefront: nothing is wrong with the paste, pdpd just cannot read the page.
#: Kept distinct from :data:`NOT_FOUND_ON_PAGE` — never tell a merchant their paste failed when
#: what actually happened is that pdpd cannot see the page (spec 01 §7's ruled distinction).
CANNOT_VERIFY = "cannot_verify"

_BODY_FIELD = "description"


class FreePublishError(Exception):
    """Base class for free-path precondition failures."""


class PdpNotFoundError(FreePublishError):
    """The PDP does not exist in this store."""


class NothingToCopyError(FreePublishError):
    """No mapped, writable field carries a value — there is nothing to hand over."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@dataclass(frozen=True)
class FreePreparation:
    """Everything the greyed-preview moment needs, in the order the merchant meets it.

    ``report`` comes first by design (design 04 §B5: findings *then* the copy). ``blocks`` is
    always ``False`` — it is carried explicitly so the free path's "warning, not a gate" rule is
    a value the UI can assert on rather than an absence it has to infer.
    """

    package: ClipboardPackage
    report: PreservationReport
    verdict: Verdict
    headline: str
    keep_working_label: str
    check_label: str
    blocks: bool = False


@dataclass(frozen=True)
class FreeVerification:
    """The result of *"I pasted and launched, now check"*."""

    status: str
    message: str
    ratio: float = 0.0
    version: PdpVersion | None = None
    diff_ref: str | None = None

    @property
    def verified(self) -> bool:
        return self.status == VERIFIED


def _load(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> Pdp:
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise PdpNotFoundError(f"no PDP {pdp_id} in this store")
    return pdp


def _candidate(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    candidate_fields: dict | None,
) -> dict:
    """The finished option to hand over: the caller's fields, else the user's WIP PDP."""
    if candidate_fields is not None:
        return dict(candidate_fields)
    wip = db.scalar(
        select(WipState).where(
            WipState.store_id == store_id,
            WipState.pdp_id == pdp_id,
            WipState.user_id == user_id,
        )
    )
    if wip is None:
        raise NothingToCopyError("no work-in-progress PDP is loaded to copy")
    return dict(wip.current_fields)


def _require_mapped(db: DbSession, store_id: uuid.UUID, candidate_fields: dict) -> str:
    """The §8 precondition, applied to the free path too, and the body it resolves to.

    The free path writes nothing, but it *verifies* against the mapped description field — an
    unmapped store has no field for pdpd to check containment on, so the precondition is real
    here rather than borrowed.
    """
    mapped = mapping_service.effective_mappings(db, store_id)
    payloads = publish_service.mapped_write_payloads(mapped, candidate_fields)
    if not payloads:
        raise NothingToCopyError(
            "nothing to copy — no mapped, writable field carries a value. "
            "Map your description field first."
        )
    body = str(candidate_fields.get(_BODY_FIELD, "") or "")
    if not body.strip():
        raise NothingToCopyError("nothing to copy — this option has no description.")
    return body


def _last_known(db: DbSession, pdp_id: uuid.UUID) -> PdpVersion | None:
    """The predecessor: the currently-live non-draft version, else the newest baseline."""
    live = db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind != "draft",
            PdpVersion.live_until.is_(None),
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )
    if live is not None:
        return live
    return db.scalar(
        select(PdpVersion)
        .where(PdpVersion.pdp_id == pdp_id, PdpVersion.kind == "baseline")
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )


def _version_body(version: PdpVersion | None, blobs: BlobStore) -> str:
    if version is None:
        return ""
    if version.body_blob_ref:
        return blobs.get(version.body_blob_ref).decode("utf-8")
    return str((version.fields or {}).get(_BODY_FIELD, ""))


def _run_safety_check(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    original_body: str,
    candidate_body: str,
    gateway: ModelGateway,
) -> Verdict:
    """Tier 1 → tier 2 over the pair. Identical to the paid path's judge call — the *findings*
    are the same; only what pdpd does with them differs (warning here, veto there)."""
    verdict = judge_tier1(original_body, candidate_body)
    return escalate_and_classify(
        db,
        store_id=store_id,
        original_body=original_body,
        candidate_body=candidate_body,
        verdict=verdict,
        gateway=gateway,
        user_id=user_id,
    ).verdict


# --- step 1: findings, then the clipboard ----------------------------------------------------
def prepare_clipboard(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    blobs: BlobStore,
    gateway: ModelGateway,
    candidate_fields: dict | None = None,
) -> FreePreparation:
    """Run the safety check as a **warning**, then build the platform-correct clipboard package.

    Never blocks. A hard fail here is information the merchant acts on — they are the one doing
    the publishing, so the decision is theirs and pdpd's job is to make sure they have the
    finding before they paste.
    """
    _load(db, store_id, pdp_id)  # tenancy: the PDP must belong to this store
    fields = _candidate(
        db, store_id=store_id, pdp_id=pdp_id, user_id=user_id, candidate_fields=candidate_fields
    )
    body = _require_mapped(db, store_id, fields)

    original = _version_body(_last_known(db, pdp_id), blobs)
    verdict = _run_safety_check(
        db,
        store_id=store_id,
        user_id=user_id,
        original_body=original,
        candidate_body=body,
        gateway=gateway,
    )

    store = db.get(Store, store_id)
    package = build_clipboard_package(
        platform=store.platform if store is not None else None, body_html=body
    )

    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user_id,
            action="pdp.free_publish.copied",
            subject_type="pdp",
            subject_id=str(pdp_id),
            prompt_text=f"format={package.format} outcome={verdict.outcome}",
        )
    )
    db.flush()

    return FreePreparation(
        package=package,
        report=build_report(verdict),
        verdict=verdict,
        headline=GREYED_HEADLINE,
        keep_working_label=KEEP_WORKING_LABEL,
        check_label=CHECK_LABEL,
        blocks=False,  # invariant: the free path never gates on the safety check
    )


# --- step 2: "I pasted and launched, now check" -----------------------------------------------
_NOT_FOUND_MESSAGE = (
    "pdpd read your live page and couldn't find the new description on it. Nothing has been "
    "recorded — this option is still saved here, unpublished. Check that you pasted into the "
    "{field} box in HTML view and saved, then try again."
)
_UNREADABLE_MESSAGE = (
    "pdpd couldn't load your live product page, so there's nothing to check against yet. "
    "Nothing has been recorded. Make sure the page is published and reachable, then try again."
)
_CANNOT_VERIFY_MESSAGE = (
    "We can't verify this page. Its content is rendered in the browser, so pdpd can't read what "
    "your customers actually see. Your paste may well have worked — pdpd just can't confirm it, "
    "so it won't record anything it hasn't checked."
)
_VERIFIED_MESSAGE = (
    "Found it — your live page is showing the new description. It's recorded as this page's "
    "current published version, and tracking starts from now."
)


def verify_paste(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    adapter,
    blobs: BlobStore,
    gateway: ModelGateway,
    candidate_fields: dict | None = None,
) -> FreeVerification:
    """Read the merchant's live public page and decide whether the paste actually landed.

    On a verified paste — and only then — an immutable ``kind=published`` /
    ``provenance=verified_paste`` version commits, closing the predecessor's ``live_until``, with
    the diff filed, the safety-check report linked, and the meter event in the same transaction.
    Every other outcome commits **nothing** to history and says plainly what happened.
    """
    pdp = _load(db, store_id, pdp_id)
    fields = _candidate(
        db, store_id=store_id, pdp_id=pdp_id, user_id=user_id, candidate_fields=candidate_fields
    )
    body = _require_mapped(db, store_id, fields)

    if not pdp.url:
        return FreeVerification(status=PAGE_UNREADABLE, message=_UNREADABLE_MESSAGE)
    page = adapter.read_public_page(pdp.url)
    if page.status_code != 200:
        return FreeVerification(status=PAGE_UNREADABLE, message=_UNREADABLE_MESSAGE)
    if is_headless(page.html, DEFAULT_CONFIG):
        return FreeVerification(status=CANNOT_VERIFY, message=_CANNOT_VERIFY_MESSAGE)

    result = text_containment(body, page.html, DEFAULT_CONFIG)
    if not result.contained:
        store = db.get(Store, store_id)
        db.add(
            AuditLog(
                store_id=store_id,
                user_id=user_id,
                action="pdp.free_publish.check_failed",
                subject_type="pdp",
                subject_id=str(pdp_id),
                prompt_text=f"ratio={result.ratio:.3f}",
            )
        )
        db.flush()
        return FreeVerification(
            status=NOT_FOUND_ON_PAGE,
            ratio=result.ratio,
            message=_NOT_FOUND_MESSAGE.format(
                field=editor_for(store.platform if store is not None else None).field_label
            ),
        )

    return _commit_verified_paste(
        db,
        store_id=store_id,
        pdp=pdp,
        user_id=user_id,
        blobs=blobs,
        gateway=gateway,
        fields=fields,
        body=body,
        ratio=result.ratio,
    )


def _commit_verified_paste(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp: Pdp,
    user_id: uuid.UUID,
    blobs: BlobStore,
    gateway: ModelGateway,
    fields: dict,
    body: str,
    ratio: float,
) -> FreeVerification:
    """The only way a free-tier version reaches history (spec 01 §8b).

    Deliberately mirrors the paid commit's invariants (append-only row, predecessor closed, diff
    filed, report linked, audit + meter in the same transaction) and differs in exactly one
    place that matters: ``provenance='verified_paste'`` — the Version Manager shows the merchant
    which of their published versions pdpd pushed and which they pasted themselves.
    """
    now = _now()
    last_known = _last_known(db, pdp.id)
    last_body = _version_body(last_known, blobs)
    if last_known is not None and last_known.live_until is None:
        last_known.live_until = now
        db.flush()

    logical = {k: v for k, v in fields.items() if k in publish_service.mappable_keys()}
    _inline, body_blob_ref = maybe_spill(body.encode("utf-8"), blobs)
    stored = dict(logical)
    if body_blob_ref is not None:
        stored.pop(_BODY_FIELD, None)

    diff_ref = blobs.put(publish_service.make_diff(last_body, body).encode("utf-8"))

    # The safety check re-runs here so the committed version carries the report of what was
    # actually published. Tier 2 costs nothing the second time: the triage cache answers every
    # fingerprint it already classified at copy time (one call per widget, not per check).
    verdict = _run_safety_check(
        db,
        store_id=store_id,
        user_id=user_id,
        original_body=last_body,
        candidate_body=body,
        gateway=gateway,
    )

    # pdp_version is append-only, so the forward link to the report is set at INSERT.
    report_id = uuid.uuid4()
    version = PdpVersion(
        store_id=store_id,
        pdp_id=pdp.id,
        content_hash=content_hash(logical),
        fields=stored,
        body_blob_ref=body_blob_ref,
        kind="published",
        provenance="verified_paste",
        live_from=now,
        created_by=user_id,
        diff_ref=diff_ref,
        judge_report_ref=report_id,
    )
    db.add(version)
    db.flush()
    judge_service.persist_verdict(
        db, store_id=store_id, version_id=version.id, verdict=verdict, report_id=report_id
    )

    record_usage_event(
        db,
        store_id=store_id,
        kind="publish",
        operation="free_verified_paste",
        user_id=user_id,
        attributes={"version_id": str(version.id), "pdp_id": str(pdp.id), "ratio": round(ratio, 4)},
    )
    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user_id,
            action="pdp.free_publish.verified",
            subject_type="pdp_version",
            subject_id=str(version.id),
        )
    )
    db.flush()

    return FreeVerification(
        status=VERIFIED,
        message=_VERIFIED_MESSAGE,
        ratio=ratio,
        version=version,
        diff_ref=diff_ref,
    )
