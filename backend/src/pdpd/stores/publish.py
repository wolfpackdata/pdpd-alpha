"""The paid publish pipeline — the universal write-back sequence (spec 01 §8a, spec 04 §5).

The one path a mapped-field change takes to a live storefront, and **no adapter may shortcut
it** (spec 04 §5). The sequence, in order, every time:

1. **Pre-read** the whole live page (product fields + rendered public page) — the source of
   truth — and file the snapshot to the blob seam (spec 04 §5.1).
2. **Merchant-deleted-media reconciliation:** a pdpd-published media item no longer on the
   live page is greyed out (spec 01 §5); publishing confirms the removal.
3. **Conflict detection** (the *your-page-changed* event, not an error): blank destination,
   destination 2× the proposal, more links in the destination, or a live page that no longer
   matches the last-known version → refuse and re-present (spec 04 §5.2).
4. **The judge** (tier 1 → tier 2): a hard fail blocks; the deterministic veto is untouchable
   (:mod:`pdpd.judge`). A per-product typed override can pass a hard fail — never bulk.
5. **Field-scoped write** of the mapped fields only — never the title, never a page create,
   never theme/CSS (the four hard constraints are the adapter's structural preconditions).
   Ordered with rollback: a partial failure re-writes the fields already written back to their
   pre-read originals, so a push failure never leaves a half-published set (spec 01 §8a).
6. **Read-back:** re-read the stored fields **and** the public page, then re-run containment +
   the manifest check — the platform itself can mangle preserved content (spec 04 §5.4).
   **Failure → auto-revert and report** (restore the pre-read originals; commit nothing).
7. **Version commit** (only on a verified read-back): an immutable ``pdp_version``
   (``kind=published``, ``provenance=pdpd_push``, ``live_from`` now) closing the predecessor's
   ``live_until``, the diff filed, the ``judge_report`` linked, the audit row, and the publish
   meter event — one transaction shape (spec 03 §5).

Write consent (D-013) is the gate in front of all of it: :mod:`pdpd.stores.publish_consent`.

**Revert runs here too.** A revert (spec 01 §11, :mod:`pdpd.stores.revert`) is a *re-push* of a
stored version, not a mutation and not a second pipeline: it enters at step 1 like any other
write and gets every guarantee above, including the deterministic veto. What differs is carried
by :class:`PublishIntent` — the committed row's provenance, that no meter event is recorded (a
revert costs no credits), and that media is not touched at all (a revert neither publishes draft
assets nor greys out deleted ones). Nothing about the judge, the read-back, or the append-only
commit is reachable from an intent.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import AdapterError
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import (
    WRITABLE_FIELDS,
    MappedFieldWrite,
    MediaKind,
    MediaUpload,
    NormalizedProduct,
    PdpField,
)
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.judge import JudgeReport
from pdpd.db.models.media import MediaItem
from pdpd.db.models.versions import PdpVersion
from pdpd.db.version_store import content_hash, maybe_spill, unified_diff_text
from pdpd.judge import (
    Determination,
    Phase,
    Verdict,
    assess_publish_containment,
    build_report,
    judge_tier1,
    normalize_text,
    visible_text,
)
from pdpd.judge.report import PreservationReport
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores import baseline as baseline_service
from pdpd.stores import credits as credit_service
from pdpd.stores import judge as judge_service
from pdpd.stores import mapping as mapping_service
from pdpd.stores import media as media_service
from pdpd.stores import metrics_baseline as metrics_baseline_service
from pdpd.stores import tracked_sku as tracked_sku_service
from pdpd.stores.judge_tier2 import escalate_and_classify
from pdpd.stores.publish_consent import (
    WriteAuthorizationRevoked,
    WriteConnectionRequired,
    get_inactive_write_connection,
    get_write_connection,
)
from pdpd.stores.usage import record_usage_event

__all__ = [
    "PUBLISHED",
    "YOUR_PAGE_CHANGED",
    "JUDGE_BLOCKED",
    "REFUSED_BUILDER",
    "REFUSED_HEADLESS",
    "AUTO_REVERTED",
    "PUSH_FAILED",
    "OVERRIDE_CONFIRMATION",
    "PublishError",
    "NothingToPublishError",
    "PdpNotFoundError",
    "InvalidOverrideError",
    "PublishOverride",
    "PublishIntent",
    "PUSH_INTENT",
    "PublishOutcome",
    "publish_pdp",
    "published_assets_library",
    "mapped_write_payloads",
    "mappable_keys",
    "make_diff",
]

# --- outcome statuses ----------------------------------------------------------------------
PUBLISHED = "published"
YOUR_PAGE_CHANGED = "your_page_changed"
JUDGE_BLOCKED = "judge_blocked"
REFUSED_BUILDER = "refused_builder"
REFUSED_HEADLESS = "refused_headless"
AUTO_REVERTED = "auto_reverted"
PUSH_FAILED = "push_failed"

_BODY_FIELD = "description"
# A live destination whose visible prose is at/under this is treated as blank (spec 04 §5.2).
_BLANK_FLOOR = 8
# Growth past this multiple of the proposal's visible length reads as a changed destination.
_LENGTH_MULTIPLE = 2.0

# The exact phrase a user must type to publish over a judge hard fail (spec 01 §6, research §7).
# Deliberately hostile friction: it is the only thing standing between a hard fail and a live
# write, so it is validated in the service — every caller, not just the HTTP route.
OVERRIDE_CONFIRMATION = "PUBLISH ANYWAY"


class PublishError(Exception):
    """Base class for publish precondition failures."""


class NothingToPublishError(PublishError):
    """No mapped, writable field carries a value to publish (nothing to push)."""


class PdpNotFoundError(PublishError):
    """The PDP does not exist in this store."""


class InvalidOverrideError(PublishError):
    """A "publish anyway" override that does not carry a reason and the exact typed confirmation.

    The override is the single bypass of the deterministic veto, so a malformed one is refused
    outright rather than treated as absent — an empty form must never read as consent.
    """


@dataclass(frozen=True)
class PublishOverride:
    """A per-product, typed "publish anyway" over a judge hard fail (spec 01 §6, research §7).

    Never bulk, always attributed and logged. A *valid* override bypasses the hard-fail block;
    the override is recorded on the committed version's ``judge_report``. Validity is not
    optional — see :meth:`validate`.
    """

    reason: str
    typed_confirmation: str

    def validate(self) -> None:
        """Raise :class:`InvalidOverrideError` unless this override carries real consent.

        Two requirements, both load-bearing: a non-blank ``reason`` (the audit trail has to be
        attributable to something) and a ``typed_confirmation`` that is exactly
        :data:`OVERRIDE_CONFIRMATION` (the friction itself). Surrounding whitespace is
        forgiven; the phrase is not — a near-miss is a refusal, never a pass.
        """
        if not self.reason.strip():
            raise InvalidOverrideError(
                "Publishing over a preservation hard fail needs a reason on the record."
            )
        if self.typed_confirmation.strip() != OVERRIDE_CONFIRMATION:
            raise InvalidOverrideError(
                "To publish over a preservation hard fail, type "
                f"{OVERRIDE_CONFIRMATION!r} exactly to confirm."
            )


@dataclass(frozen=True)
class PublishIntent:
    """*Why* this run of the pipeline is pushing — the one thing that varies between callers.

    The sequence itself never varies: every write to a storefront goes through the same seven
    steps, and no caller may shortcut it (spec 04 §5). What legitimately differs is the meaning
    of the resulting version and whether the push is a billable act. A normal publish uses
    :data:`PUSH_INTENT`; a revert (spec 01 §11) supplies its own — which is why revert is *not*
    a second pipeline, only a different intent through the same one.

    ``meter`` is the load-bearing one: a revert costs no credits (FR-5), so it is the single
    publish path that records no ``publish`` meter event. Every other guarantee — the judge, the
    read-back, auto-revert, the append-only commit — is unconditional and is not expressible here
    on purpose.
    """

    #: The committed version's ``provenance`` (``pdpd_push`` or ``revert_of``).
    provenance: str = "pdpd_push"
    #: For a revert: the stored version this push restores. Recorded on the appended row.
    revert_of_version_id: uuid.UUID | None = None
    #: Groups this push into a bulk run (ADR 0002's first-class run grouping).
    bulk_run_id: uuid.UUID | None = None
    #: Whether to record the ``publish`` meter event. False only for revert (FR-5).
    meter: bool = True
    #: Whether this push touches media **at all** — publishing pending draft items, greying out
    #: merchant-deleted ones, and confirming those removals. False for a revert, which is
    #: content-only: FR-5 rules that a revert never strips media pdpd added and that removal is
    #: always its own act, so a revert must not change an asset's state as a *side effect* —
    #: not even to record a deletion it noticed. The next publish reconciles that.
    touches_media: bool = True
    #: Whether the destination *shape* heuristics run (blank / 2×-length / more-links). They
    #: exist to catch a destination that is not the page pdpd thinks it is; on a revert both
    #: sides are pdpd's own stored versions and a shorter target is the literal intent, so only
    #: the last-known-mismatch check — the one that actually detects a merchant edit — applies.
    shape_conflict_checks: bool = True
    #: Consulted at the commit, with this page's judge verdict, to decide whether the credit
    #: debit is written. ``None`` means "always charge a metered bulk page"; the bulk pipeline
    #: supplies one so the confidence sample's pages are never debited in the first place
    #: (:mod:`pdpd.stores.bulk_sample`). It never affects the ``publish`` usage event, the judge,
    #: the read-back, or anything else — it decides money and nothing but money.
    meter_decision: Callable[[Verdict], bool] | None = None

    @property
    def is_revert(self) -> bool:
        return self.provenance == "revert_of"

    def charges_credits(self, verdict: Verdict) -> bool:
        """Whether this push appends a ``meter_debit`` to the credit ledger (spec 03 §5).

        **The billable unit is one PDP successfully published in a bulk run** (planning 05 §2:
        *"Nothing else ticks"*; the meter is the paid line on bulk). So a push charges credits
        when it both meters and belongs to a run:

        * a **revert** never charges — ``meter`` is already False for it (FR-5);
        * a **hand publish** records its ``publish`` usage event (it is usage, and the Usage
          dashboard and the NFR measurements read it) but appends no ledger debit, because the
          subscription is what pays for hand publishing;
        * a **bulk page** does both, in one transaction with its version — **unless**
          :attr:`meter_decision` says this page joined the run's confidence sample, which bills
          nothing (spec 01 §12.7).

        The decision takes the page's ``verdict`` because it is made *here*, inside the version's
        own transaction, with the judge's result in hand. That is what lets a sampled page have
        **zero** credit events rather than a debit and a refund.
        """
        if not (self.meter and self.bulk_run_id is not None):
            return False
        return self.meter_decision is None or self.meter_decision(verdict)


#: The ordinary paid publish: pdpd_push provenance, metered, all checks, media published.
PUSH_INTENT = PublishIntent()


@dataclass
class PublishOutcome:
    """The result of a publish attempt — one of the seven statuses, with its evidence."""

    status: str
    message: str
    snapshot_ref: str | None = None
    version: PdpVersion | None = None
    judge_report: JudgeReport | None = None
    report: PreservationReport | None = None
    diff_ref: str | None = None
    verdict: Verdict | None = None
    reverted: bool = False
    media_published: int = 0
    greyed_media_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)
    confirmed_removed_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)
    conflict_reason: str | None = None

    @property
    def committed(self) -> bool:
        return self.status == PUBLISHED


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# --- pure helpers (unit-tested) ------------------------------------------------------------
def link_count(html: str) -> int:
    """The number of hyperlinks (``<a href>``) in an HTML fragment/page."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    return sum(1 for a in soup.find_all("a") if a.get("href"))


def _norm_visible(html: str) -> str:
    return normalize_text(visible_text(html or ""))


def detect_conflict(
    *,
    last_known_desc: str,
    live_desc: str,
    candidate_desc: str,
    shape_checks: bool = True,
) -> str | None:
    """The *your-page-changed* check (spec 04 §5.2). Returns a reason, or ``None`` if clear.

    Four signals, any of which means the destination is not the version pdpd last knew:
    the live page no longer matches the last-known version, the destination is blank, the
    destination is more than twice the proposal's length, or it carries more links than the
    proposal. None is an error — each re-presents the page to the user.

    ``shape_checks=False`` keeps only the **first** signal — the mismatch against the last-known
    version, which is the one that actually detects a merchant edit underneath us. The other
    three compare the destination to the *proposal's* shape, and on a revert (spec 01 §11) a
    shorter, less-linked target is precisely what the user asked to restore; running them there
    would refuse every revert that undoes an expansion. The mismatch check still runs, so a
    revert onto a page the merchant changed by hand is still refused and re-presented.
    """
    live_norm = _norm_visible(live_desc)
    last_norm = _norm_visible(last_known_desc)
    cand_norm = _norm_visible(candidate_desc)

    # Live no longer matches the last-known version — the merchant changed it underneath us.
    if last_norm != live_norm:
        return (
            "Your live page changed since pdpd last read it. Review the current page before "
            "publishing so pdpd doesn't overwrite an edit you didn't make here."
        )
    if not shape_checks:
        return None
    # Blank destination — the live page has no body where the description should be.
    if len(cand_norm) > _BLANK_FLOOR and len(live_norm) <= _BLANK_FLOOR:
        return "Your live page is blank where pdpd expected the current description."
    # Destination is more than twice the proposal — a different, larger page than we're replacing.
    if len(cand_norm) > 0 and len(live_norm) > _LENGTH_MULTIPLE * len(cand_norm):
        return "Your live page is much longer than the version pdpd is about to publish."
    # More links in the destination than the proposal — the live page carries links ours doesn't.
    if link_count(live_desc) > link_count(candidate_desc):
        return "Your live page has links the version pdpd is publishing doesn't include."
    return None


def make_diff(old_desc: str, new_desc: str) -> str:
    """A unified text diff of the predecessor description vs the new one (filed to the blobs).

    Delegates to the version store's one diff primitive so the artifact filed here and the
    version-pair diff re-derived later (:func:`pdpd.stores.versions.diff_versions`) are the same
    bytes, not merely the same idea.
    """
    return unified_diff_text(old_desc, new_desc)


# --- pre-read snapshot & media -------------------------------------------------------------
def _live_media_urls(product: NormalizedProduct) -> set[str]:
    """The media urls currently on the live product (for merchant-deletion reconciliation)."""
    return {m.url for m in product.media}


def _pdpd_media_platform_url(item: MediaItem) -> str | None:
    """The platform url a pdpd-added item lives under once published (mock: ``shopify-cdn://``).

    A YouTube link is its own url; an image's is derived from its content-addressed blob ref —
    the same address ``upload_media`` produces. ``None`` for an unpublishable/unplaced item.
    """
    if item.kind == media_service.YOUTUBE_KIND:
        return item.youtube_url
    if item.blob_ref is not None:
        return f"shopify-cdn://{item.blob_ref}"
    return None


def reconcile_deleted_media(
    published_items: list[MediaItem], live_urls: set[str]
) -> list[MediaItem]:
    """Grey out pdpd-published media absent from the live page (spec 01 §5). Returns the greyed.

    Doing nothing is safe: greyed media is invisible to render, diff, and judge; publishing the
    page later confirms the removal. This mutates the ``state`` of any now-missing item to
    ``greyed_out`` and returns them for reporting.
    """
    greyed: list[MediaItem] = []
    for item in published_items:
        url = _pdpd_media_platform_url(item)
        if url is not None and url not in live_urls:
            item.state = "greyed_out"
            greyed.append(item)
    return greyed


def published_assets_library(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID | None = None
) -> list[MediaItem]:
    """The store's Published Assets Library — the ``published`` pdpd media (spec 01 §5)."""
    stmt = select(MediaItem).where(MediaItem.store_id == store_id, MediaItem.state == "published")
    if pdp_id is not None:
        stmt = stmt.where(MediaItem.pdp_id == pdp_id)
    return list(db.scalars(stmt.order_by(MediaItem.position.asc().nulls_last())))


# --- version reading -----------------------------------------------------------------------
def _read_version_desc(version: PdpVersion, blobs: BlobStore) -> str:
    fields = dict(version.fields or {})
    if version.body_blob_ref:
        return blobs.get(version.body_blob_ref).decode("utf-8")
    return str(fields.get(_BODY_FIELD, ""))


def _last_known_version(db: DbSession, pdp_id: uuid.UUID) -> PdpVersion | None:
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


# --- write payloads ------------------------------------------------------------------------
def _write_payloads(mapped: dict[str, str], candidate_fields: dict) -> list[MappedFieldWrite]:
    """The field-scoped write set: mapped **writable** fields that carry a candidate value.

    Only fields the user mapped, only the writable ones, only where the candidate has a value —
    never the title (``title_readonly`` is not in ``WRITABLE_FIELDS``), never ``media`` (media
    has its own additive path). Description leads so a rollback restores the load-bearing field
    first.
    """
    order = {
        PdpField.DESCRIPTION.value: 0,
        PdpField.SEO_DESCRIPTION.value: 1,
        PdpField.BULLETS.value: 2,
        PdpField.TAGS.value: 3,
    }
    payloads: list[MappedFieldWrite] = []
    for pdp_field, address in mapped.items():
        if pdp_field == PdpField.MEDIA.value:
            continue
        try:
            field_enum = PdpField(pdp_field)
        except ValueError:
            continue
        if field_enum not in WRITABLE_FIELDS:
            continue  # title_readonly and anything non-writable never reach a write
        value = candidate_fields.get(pdp_field)
        if value is None:
            continue
        payloads.append(
            MappedFieldWrite(field=field_enum, platform_address=address, value=str(value))
        )
    payloads.sort(key=lambda p: order.get(p.field.value, 99))
    return payloads


def mapped_write_payloads(mapped: dict[str, str], candidate_fields: dict) -> list[MappedFieldWrite]:
    """Public view of the field-scoped write set (:func:`_write_payloads`).

    The free clipboard path (:mod:`pdpd.stores.free_publish`) shares the §8 mapping precondition
    with the paid path: both resolve "which mapped, writable fields does this option actually
    carry a value for". Sharing the resolver is what keeps the two paths from drifting into
    different answers about what counts as mapped.
    """
    return _write_payloads(mapped, candidate_fields)


def _native_original(
    product: NormalizedProduct,
    field: PdpField,
    address: str,
    native_addresses: frozenset[str],
) -> str | None:
    """The pre-read value of a *native* write address, or ``None`` if the read can't expose it.

    Driven off the write's **normalized field** and the adapter's **declared** ``native_addresses``
    — never off hardcoded per-platform address strings. The address vocabulary differs by platform
    (Shopify's ``seo.description`` / ``tags`` vs BigCommerce's ``meta_description`` /
    ``search_keywords``), but both normalize to the same pdpd fields, so capturing off the field
    rolls every adapter's native writes back the same way and a new platform can't silently
    reintroduce a partial-restore gap (the M9 regression this replaced: a BigCommerce
    ``seo_description`` / ``tags`` write was left un-restored on auto-revert because only Shopify's
    address strings were recognized).

    ``None`` is the honest answer for a metafield address (D-016): it is absent from
    ``native_addresses``, its current value is not carried on the normalized read, so pdpd has
    nothing to restore it *to*. Returning ``None`` rather than ``""`` keeps "no original captured"
    distinguishable from "the original was empty", which is what lets :func:`_restore` be driven
    off the capture alone.
    """
    if address not in native_addresses:
        return None  # a metafield / non-native address — the normalized read doesn't carry it
    if field is PdpField.DESCRIPTION:
        return product.description_html or ""
    if field is PdpField.SEO_DESCRIPTION:
        return product.seo_description or ""
    if field is PdpField.TAGS:
        return ", ".join(product.tags)
    return None


def _field_originals(
    product: NormalizedProduct,
    payloads: list[MappedFieldWrite],
    native_addresses: frozenset[str],
) -> dict[str, str]:
    """Pre-read original values keyed by platform address, for rollback / auto-revert.

    **The single source of truth for what can be restored.** An address appears here if and only
    if it is a native field the normalized read exposed; :func:`_restore` restores exactly these
    and nothing else. Addresses the read cannot expose (metafields, D-016) are simply absent —
    there is no second allowlist that could drift out of step with this one. ``native_addresses``
    is the adapter's own declaration
    (:attr:`~pdpd.adapters.normalized.Capabilities.native_addresses`), so this capture is
    platform-neutral — it does not know or care which platform it is restoring.
    """
    originals: dict[str, str] = {}
    for payload in payloads:
        original = _native_original(
            product, payload.field, payload.platform_address, native_addresses
        )
        if original is not None:
            originals[payload.platform_address] = original
    return originals


def _restore(
    adapter: PlatformAdapter,
    platform_product_id: str,
    written: list[MappedFieldWrite],
    originals: dict[str, str],
) -> None:
    """Re-write already-written fields back to their pre-read originals (rollback / auto-revert).

    Restores in reverse write order, driven off ``originals`` — every field whose pre-read value
    :func:`_field_originals` captured is restored, and a field it could not capture (a metafield,
    D-016) is left alone rather than blanked. Restoration failures are swallowed — we are already
    on the failure path and must not mask the original cause.
    """
    for payload in reversed(written):
        if payload.platform_address not in originals:
            continue
        original = originals[payload.platform_address]
        try:
            adapter.write_fields(
                platform_product_id,
                (
                    MappedFieldWrite(
                        field=payload.field,
                        platform_address=payload.platform_address,
                        value=original,
                    ),
                ),
            )
        except AdapterError:  # pragma: no cover - best-effort restore
            continue


# --- the sequence --------------------------------------------------------------------------
def publish_pdp(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    gateway: ModelGateway,
    candidate_fields: dict | None = None,
    override: PublishOverride | None = None,
    intent: PublishIntent = PUSH_INTENT,
) -> PublishOutcome:
    """Run the paid publish sequence for one PDP (spec 01 §8a, spec 04 §5).

    ``intent`` says *why* this push is happening — an ordinary publish (the default,
    :data:`PUSH_INTENT`) or a revert (spec 01 §11). It changes what the committed version
    *means* and whether the push is billed; it never changes the sequence, which is why revert
    reuses this function rather than reimplementing the write-back.

    ``candidate_fields`` defaults to the session's WIP body (the approved WIP PDP). Raises
    :class:`WriteConnectionRequired` if write consent has not been granted (D-013),
    :class:`PdpNotFoundError` / :class:`NothingToPublishError` / :class:`InvalidOverrideError`
    on precondition failures, and otherwise returns a :class:`PublishOutcome` whose ``status``
    is one of the seven results — the sequence's outcomes are re-presented, never raised.
    """
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise PdpNotFoundError(f"no PDP {pdp_id} in this store")

    # Write consent gate (D-013): the second, explicit authorization must exist *and* be in force.
    # A revoked or expired authorization degrades honestly (issue #88) — a distinct, satisfiable
    # reason, not the same sentence as "never authorized" — and the live page is untouched: this
    # gate raises before a single adapter call.
    if get_write_connection(db, store_id) is None:
        if get_inactive_write_connection(db, store_id) is not None:
            raise WriteAuthorizationRevoked(
                "Your write authorization is no longer valid. Re-authorize to publish to your "
                "live store — nothing has changed on your page."
            )
        raise WriteConnectionRequired(
            "Publishing to your live store needs a one-time write authorization."
        )

    # The override is the only bypass of the deterministic veto, so it is validated *here* —
    # before a single adapter call — and not merely at the HTTP edge: every caller of this
    # service gets the friction, and a malformed override never reaches the hard-fail gate.
    if override is not None:
        override.validate()

    mapped = mapping_service.effective_mappings(db, store_id)
    if candidate_fields is None:
        wip = db.scalar(
            select(WipState).where(
                WipState.store_id == store_id,
                WipState.pdp_id == pdp_id,
                WipState.user_id == user_id,
            )
        )
        if wip is None:
            raise NothingToPublishError("no WIP PDP is loaded to publish")
        candidate_fields = dict(wip.current_fields)

    payloads = _write_payloads(mapped, candidate_fields)
    if not payloads:
        raise NothingToPublishError(
            "nothing to publish — no mapped, writable field carries a value"
        )
    candidate_desc = str(candidate_fields.get(_BODY_FIELD, ""))

    # 1. Pre-read the whole live page — the source of truth — and snapshot it to the blob seam.
    product = adapter.read_product(pdp.platform_product_id)
    public_before = adapter.read_public_page(pdp.url) if pdp.url else None
    snapshot = {
        "pdp_id": str(pdp_id),
        "read_at": _now().isoformat(),
        "product": {
            "description_html": product.description_html,
            "seo_title": product.seo_title,
            "seo_description": product.seo_description,
            "tags": list(product.tags),
            "media": [m.url for m in product.media],
        },
        "public_page": None
        if public_before is None
        else {"status_code": public_before.status_code, "html": public_before.html},
    }
    snapshot_ref = blobs.put(json.dumps(snapshot, sort_keys=True).encode("utf-8"))
    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user_id,
            action="pdp.publish.preread",
            subject_type="pdp",
            subject_id=str(pdp_id),
            prompt_text=snapshot_ref,
        )
    )
    db.flush()

    # 1b. Baseline capture — the pristine original, before a single field is written (issue #55).
    # This read *is* the pristine page for a PDP pdpd has never touched, and it is the last
    # moment it exists: step 5 overwrites the platform's copy. Idempotent, so a page whose
    # baseline was captured at first edit just gets an indexed lookup here.
    baseline_service.ensure_baseline_for_product(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        product=product,
        blobs=blobs,
        user_id=user_id,
    )

    # 1c. Metrics baseline — the pre-edit KPI t₀ (spec 03 §6, issue #64), captured before the write
    # beside the pristine-content baseline above. Reads the platform's current reports for the SKU
    # across the trailing windows on first edit; idempotent thereafter (an indexed lookup, no read),
    # so a revert or a re-publish of an already-baselined page pays nothing here.
    metrics_baseline_service.ensure_metrics_baseline(
        db, store_id=store_id, pdp=pdp, adapter=adapter
    )

    # 2. Merchant-deleted-media reconciliation (spec 01 §5): grey out pdpd-published media gone
    # from the live page. Doing nothing is safe; a successful publish below confirms the removal.
    # A revert skips this entirely (``touches_media=False``): greying an asset is still a change
    # to an asset's state, and a revert may not make one as a side effect (FR-5).
    greyed: list[MediaItem] = []
    if intent.touches_media:
        live_urls = _live_media_urls(product)
        already_published = [
            m
            for m in media_service.list_pdp_media(db, store_id=store_id, pdp_id=pdp_id)
            if m.state == "published"
        ]
        greyed = reconcile_deleted_media(already_published, live_urls)
        if greyed:
            db.flush()

    live_desc = product.description_html or ""
    last_known = _last_known_version(db, pdp_id)
    last_known_desc = _read_version_desc(last_known, blobs) if last_known is not None else live_desc

    # 3. Conflict detection — the your-page-changed event (spec 04 §5.2). Refuse, re-present.
    conflict = detect_conflict(
        last_known_desc=last_known_desc,
        live_desc=live_desc,
        candidate_desc=candidate_desc,
        shape_checks=intent.shape_conflict_checks,
    )
    if conflict is not None:
        return PublishOutcome(
            status=YOUR_PAGE_CHANGED,
            message=conflict,
            snapshot_ref=snapshot_ref,
            conflict_reason=conflict,
            greyed_media_ids=tuple(m.id for m in greyed),
        )

    # 3b. Pre-publish containment — a builder-owned or headless live page can't be written
    # through the mapped field; refuse distinctly (spec 01 §7, containment jobs 1 & 3).
    if public_before is not None:
        pre = assess_publish_containment(
            mapped_text=live_desc,
            page_html=public_before.html,
            status_code=public_before.status_code,
            template_signal=product.template_signal,
            phase=Phase.PRE_PUBLISH,
        )
        if pre.determination is Determination.BUILDER_REFUSAL:
            return PublishOutcome(
                status=REFUSED_BUILDER,
                message=pre.message,
                snapshot_ref=snapshot_ref,
                greyed_media_ids=tuple(m.id for m in greyed),
            )
        if pre.determination is Determination.HEADLESS_REFUSAL:
            return PublishOutcome(
                status=REFUSED_HEADLESS,
                message=pre.message,
                snapshot_ref=snapshot_ref,
                greyed_media_ids=tuple(m.id for m in greyed),
            )

    # 4. The judge (tier 1 → tier 2). The deterministic veto blocks a hard fail; a per-product
    # typed override can pass it (never bulk). original = the pre-read live body (source of truth).
    verdict = judge_tier1(live_desc, candidate_desc)
    tier2 = escalate_and_classify(
        db,
        store_id=store_id,
        original_body=live_desc,
        candidate_body=candidate_desc,
        verdict=verdict,
        gateway=gateway,
        user_id=user_id,
    )
    verdict = tier2.verdict
    if verdict.blocks_publish and override is None:
        return PublishOutcome(
            status=JUDGE_BLOCKED,
            message="Publish blocked — pdpd could not prove everything survived the rewrite.",
            snapshot_ref=snapshot_ref,
            report=build_report(verdict),
            verdict=verdict,
            greyed_media_ids=tuple(m.id for m in greyed),
        )

    # 5. Field-scoped write of mapped fields only — ordered with rollback (spec 01 §8a).
    originals = _field_originals(product, payloads, adapter.capabilities().native_addresses)
    written: list[MappedFieldWrite] = []
    try:
        for payload in payloads:
            adapter.write_fields(pdp.platform_product_id, (payload,))
            written.append(payload)
    except AdapterError as exc:
        _restore(adapter, pdp.platform_product_id, written, originals)
        return PublishOutcome(
            status=PUSH_FAILED,
            message=(
                "The publish couldn't be completed and pdpd rolled back the partial change — "
                f"your live page is untouched. You can retry. ({exc})"
            ),
            snapshot_ref=snapshot_ref,
            reverted=True,
            greyed_media_ids=tuple(m.id for m in greyed),
        )

    # 6. Read-back: re-read the public page and re-run containment + the manifest check. The
    # platform itself can mangle preserved content (spec 04 §5.4). Failure → auto-revert.
    readback_ok = True
    readback_message = ""
    if pdp.url:
        public_after = adapter.read_public_page(pdp.url)
        assessment = assess_publish_containment(
            mapped_text=candidate_desc,
            page_html=public_after.html,
            status_code=public_after.status_code,
            template_signal=product.template_signal,
            phase=Phase.READ_BACK,
        )
        if not assessment.verified:
            readback_ok = False
            readback_message = assessment.message
    # Manifest re-check on the platform-stored value: did the platform drop entities we wrote?
    if readback_ok:
        stored_desc = _stored_description(
            adapter, pdp.platform_product_id, payloads, candidate_desc
        )
        readback_verdict = judge_tier1(candidate_desc, stored_desc)
        if readback_verdict.blocks_publish:
            readback_ok = False
            readback_message = (
                "pdpd couldn't confirm the platform stored the description intact "
                "(a silent publish failure)."
            )

    if not readback_ok:
        _restore(adapter, pdp.platform_product_id, written, originals)
        db.add(
            AuditLog(
                store_id=store_id,
                user_id=user_id,
                action="pdp.publish.auto_reverted",
                subject_type="pdp",
                subject_id=str(pdp_id),
                prompt_text=readback_message,
            )
        )
        db.flush()
        return PublishOutcome(
            status=AUTO_REVERTED,
            message=(
                "Your live site is untouched — the platform didn't preserve the change, so pdpd "
                f"reverted it. {readback_message}"
            ),
            snapshot_ref=snapshot_ref,
            reverted=True,
            greyed_media_ids=tuple(m.id for m in greyed),
        )

    # 7. Version commit — an immutable published row closing the predecessor, the diff filed,
    # the judge report linked, media published, the audit row, and the publish meter event.
    return _commit_publish(
        db,
        store_id=store_id,
        pdp=pdp,
        user_id=user_id,
        adapter=adapter,
        blobs=blobs,
        candidate_fields=candidate_fields,
        candidate_desc=candidate_desc,
        last_known=last_known,
        last_known_desc=last_known_desc,
        verdict=verdict,
        override=override,
        snapshot_ref=snapshot_ref,
        greyed=greyed,
        intent=intent,
    )


def _stored_description(
    adapter: PlatformAdapter,
    platform_product_id: str,
    payloads: list[MappedFieldWrite],
    candidate_desc: str,
) -> str:
    """The description the platform reports it stored (the read-back of stored fields)."""
    if not any(p.field is PdpField.DESCRIPTION for p in payloads):
        return candidate_desc
    product = adapter.read_product(platform_product_id)
    return product.description_html or ""


def _commit_publish(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp: Pdp,
    user_id: uuid.UUID,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    candidate_fields: dict,
    candidate_desc: str,
    last_known: PdpVersion | None,
    last_known_desc: str,
    verdict: Verdict,
    override: PublishOverride | None,
    snapshot_ref: str,
    greyed: list[MediaItem],
    intent: PublishIntent = PUSH_INTENT,
) -> PublishOutcome:
    """Append the immutable published version and everything that commits with it (spec 04 §5.5)."""
    now = _now()

    # Close the predecessor's temporal validity (the only permitted pdp_version UPDATE).
    if last_known is not None and last_known.live_until is None:
        last_known.live_until = now
        db.flush()

    # The published version — mapped fields only, content-addressed, body spilled over threshold.
    logical_fields = {k: v for k, v in candidate_fields.items() if k in _mappable_keys()}
    digest = content_hash(logical_fields)
    inline_body, body_blob_ref = maybe_spill(candidate_desc.encode("utf-8"), blobs)
    stored_fields = dict(logical_fields)
    if body_blob_ref is not None:
        stored_fields.pop(_BODY_FIELD, None)

    diff_ref = blobs.put(make_diff(last_known_desc, candidate_desc).encode("utf-8"))

    # Pre-generate the judge_report id so the version can carry ``judge_report_ref`` at INSERT:
    # ``pdp_version`` is append-only (its only permitted UPDATE closes ``live_until``), so the
    # forward link must be set now, not patched on afterward.
    report_id = uuid.uuid4()
    version = PdpVersion(
        store_id=store_id,
        pdp_id=pdp.id,
        content_hash=digest,
        fields=stored_fields,
        body_blob_ref=body_blob_ref,
        kind="published",
        provenance=intent.provenance,
        revert_of_version_id=intent.revert_of_version_id,
        bulk_run_id=intent.bulk_run_id,
        live_from=now,
        created_by=user_id,
        diff_ref=diff_ref,
        judge_report_ref=report_id,
    )
    db.add(version)
    db.flush()

    # The judge report, keyed to the version and to the id the version already points at.
    report_row = judge_service.persist_verdict(
        db, store_id=store_id, version_id=version.id, verdict=verdict, report_id=report_id
    )
    if override is not None and verdict.blocks_publish:
        judge_service.record_override(
            db,
            report_id=report_row.id,
            user_id=user_id,
            reason=override.reason,
            typed_confirmation=override.typed_confirmation,
        )

    # Media publish: draft media → published (the Published Assets Library); greyed → confirmed.
    # A revert does neither — it is content-only, so it neither adds nor strips assets (FR-5).
    media_published = (
        _publish_media(db, adapter, store_id=store_id, pdp=pdp) if intent.touches_media else 0
    )
    confirmed = _confirm_removed(greyed) if intent.touches_media else []
    if greyed:
        db.flush()

    # The publish meter event — one transaction with the version commit (spec 03 §5). A revert
    # is the one publish path that records none: it costs no credits (FR-5, spec 01 §11).
    if intent.meter:
        record_usage_event(
            db,
            store_id=store_id,
            kind="publish",
            operation="publish_pdp",
            user_id=user_id,
            attributes={"version_id": str(version.id), "pdp_id": str(pdp.id)},
        )

    # THE MONEY EVENT. One credit debit for one PDP successfully published in a bulk run — in
    # this transaction, beside the version row it names (spec 03 §5, ADR 0002). Nothing about
    # this is defensive: it is the *only* moment at which a debit can be written such that a
    # worker killed a microsecond later leaves a published page that is billed exactly once and a
    # rolled-back page that is billed not at all. The partial unique index
    # ``uq_credit_ledger_meter_version`` is the backstop for the case this code cannot see — two
    # workers, or a resumed claim that somehow reached the same version twice.
    if intent.charges_credits(verdict):
        credit_service.record_meter_debit(
            db,
            store_id=store_id,
            version_id=version.id,
            bulk_run_id=intent.bulk_run_id,
            tier=credit_service.store_tier(db, store_id=store_id),
            pdp_id=pdp.id,
        )

    # A SKU published through pdpd is always tracked, on every tier (R8, issue #64). Recorded at
    # the commit — a real publish, not the pre-read — so an attempt that never committed does not
    # enter the population. Idempotent: a re-publish or a revert of an already-tracked SKU is a
    # no-op, and a SKU tracked only by its sale window is upgraded to pdpd_published (so it never
    # leaves the population). This never touches the pre-edit baseline captured above.
    tracked_sku_service.track_pdpd_published(db, store_id=store_id, pdp_id=pdp.id, at=now)

    # Audit the publish (spec 08 §4). A revert audits under its own action so the log
    # distinguishes "pdpd wrote new copy here" from "pdpd restored copy here".
    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user_id,
            action="pdp.revert" if intent.is_revert else "pdp.publish",
            subject_type="pdp_version",
            subject_id=str(version.id),
        )
    )
    db.flush()

    return PublishOutcome(
        status=PUBLISHED,
        message=(
            "Reverted — your live page now shows the version you restored."
            if intent.is_revert
            else "Published — your live page now shows the new description."
        ),
        snapshot_ref=snapshot_ref,
        version=version,
        judge_report=report_row,
        report=build_report(verdict),
        diff_ref=diff_ref,
        verdict=verdict,
        media_published=media_published,
        greyed_media_ids=tuple(m.id for m in greyed),
        confirmed_removed_ids=tuple(m.id for m in confirmed),
    )


def mappable_keys() -> frozenset[str]:
    """The pdpd field keys a version payload may carry (the writable set + the read body key)."""
    return frozenset({f.value for f in WRITABLE_FIELDS} | {_BODY_FIELD})


#: Kept as the module-private spelling the paid sequence already reads.
_mappable_keys = mappable_keys


def _publish_media(
    db: DbSession, adapter: PlatformAdapter, *, store_id: uuid.UUID, pdp: Pdp
) -> int:
    """Publish this PDP's draft media: append to the platform, flip state → ``published``.

    Additive-only and primary-frozen are the adapter's structural guarantees (``upload_media``
    never returns a primary item). Draft media becomes the store's Published Assets Library.
    """
    count = 0
    for item in media_service.list_pdp_media(db, store_id=store_id, pdp_id=pdp.id):
        if item.state != "draft" or item.position is None:
            continue
        if item.kind == media_service.IMAGE_KIND and item.blob_ref is not None:
            adapter.upload_media(
                pdp.platform_product_id,
                MediaUpload(
                    kind=MediaKind.IMAGE,
                    content_hash=item.blob_ref,
                    filename=item.filename,
                    alt=None,
                ),
            )
        item.state = "published"
        count += 1
    if count:
        db.flush()
    return count


def _confirm_removed(greyed: list[MediaItem]) -> list[MediaItem]:
    """Publishing confirms a merchant-deleted item's removal: greyed_out → confirmed_removed."""
    for item in greyed:
        item.state = "confirmed_removed"
    return greyed
