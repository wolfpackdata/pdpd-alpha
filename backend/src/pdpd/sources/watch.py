"""Scheduled + on-demand source watching: detect, draft, digest — never publish (issue #98).

Spec 01 §16.5. This is the recurring half of the external-source add-on, and its whole shape is
governed by one sentence from the product's spine: **pdpd never writes to the live store without a
person.** A watch therefore ends in a *draft* and a *digest*, and it is structurally incapable of
doing anything else — no adapter, no publish service, and no credit ledger is imported anywhere in
this module. A detection is not a publish, so it writes no meter debit (M6's exactly-one-credit-
event-per-published-page is untouched by a watch run, and a test asserts the ledger stays empty).

**Change detection is content-hash based.** :class:`~pdpd.db.models.watch.SourceWatch` remembers the
content hash the last completed check saw, seeded from the source's ingested hash. A tick whose
re-read hashes identically produces **no draft and no notification** — the unchanged case must be
silent, or a monthly watch becomes a monthly nuisance.

**What a detection produces.** For every PDP the source is linked to
(:class:`~pdpd.db.models.watch.SourcePdpLink`), one draft version:

* a **supersession** when a *bound identifier* changed value — the surgical in-place swap plus the
  "previous part numbers" line (:mod:`pdpd.sources.supersession`), not a re-write;
* otherwise a **flesh-out** turn through the ordinary loop (:mod:`pdpd.sources.fleshout`), so M2's
  fence-and-mask and emission bound apply;

and either way the **M3 preservation judge** runs over (live body, candidate) and its verdict is
persisted as the draft's ``judge_report``. The draft is an append-only ``pdp_version``
(``kind=draft``), so M4's history and revert apply to it exactly as to any other version.

**The draft never touches the merchant's WIP.** A watch drafts from the pristine/live version — the
same base :func:`pdpd.stores.editing.loadable_version` gives the editor — so a run that fires while
someone is mid-edit cannot clobber their session.

**One digest per run, never one per page** (spec 01 §13). A run over forty watches that detects
twelve changes writes one :class:`~pdpd.db.models.notifications.Notification` with twelve entries.
A run that detects nothing writes none at all. Every entry is machine-readable — ids, hashes, and
outcome codes (D-023); the client authors the merchant's copy.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.ai.fence_mask import extract_defined_classes
from pdpd.ai.prompt_assembly import assemble_session_prompt
from pdpd.db.models.catalog import CssTemplate, Pdp
from pdpd.db.models.notifications import Notification
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.versions import PdpVersion
from pdpd.db.models.watch import SourcePdpLink, SourceWatch, WatchRun
from pdpd.db.version_store import content_hash, maybe_spill
from pdpd.judge.tier1 import judge_tier1
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.sources import fleshout as fleshout_service
from pdpd.sources.binding import payload_facts
from pdpd.sources.fetcher import FetchError, SourceFetcher
from pdpd.sources.identifiers import canonical_id_for_label
from pdpd.sources.ingest import normalized_to_payload, pre_fetch_url_refusal
from pdpd.sources.interface import IngestError, NormalizedSource, SourceKind
from pdpd.sources.schedule import WatchPreset, is_due
from pdpd.sources.supersession import supersede_part_number
from pdpd.sources.web import parse_web_source
from pdpd.stores import editing as editing_service
from pdpd.stores import judge as judge_service
from pdpd.stores import versions as version_queries

__all__ = [
    "MAX_SOURCES_PER_PDP",
    "WatchError",
    "WatchReason",
    "CheckOutcome",
    "DetectionOutcome",
    "SourceCheck",
    "DigestEntry",
    "WatchCheck",
    "RunOutcome",
    "link_source_to_pdp",
    "unlink_source_from_pdp",
    "linked_pdp_ids",
    "create_watch",
    "get_watch",
    "list_watches",
    "set_watch_enabled",
    "delete_watch",
    "due_watches",
    "recheck_source",
    "run_watches",
]

#: ADR 0004 / spec 01 §16.1: a PDP connects **1–2** sources, never a pile.
MAX_SOURCES_PER_PDP = 2

#: The body field a draft's copy lives in — the same one the editor rewrites.
_BODY_FIELD = "description"


class WatchReason(StrEnum):
    """Machine-readable refusal codes for the watch surface (D-023) — never merchant copy."""

    SOURCE_NOT_FOUND = "source_not_found"
    PDP_NOT_FOUND = "pdp_not_found"
    WATCH_NOT_FOUND = "watch_not_found"
    TOO_MANY_SOURCES = "too_many_sources"
    UNKNOWN_PRESET = "unknown_preset"
    INVALID_PLACEMENT = "invalid_placement"


class WatchError(Exception):
    """A watch operation was refused for a machine-stateable reason (carries a code)."""

    def __init__(self, reason: WatchReason, *, detail: str | None = None) -> None:
        super().__init__(detail or reason.value)
        self.reason = reason
        self.detail = detail


class CheckOutcome(StrEnum):
    """What one watch's re-read concluded."""

    UNCHANGED = "unchanged"  # same content hash → no draft, no digest entry
    CHANGED = "changed"  # a new content hash → drafts + digest entries
    NOT_REMOTELY_CHECKABLE = "not_remotely_checkable"  # an uploaded file has no remote to re-read
    RECHECK_REFUSED = "recheck_refused"  # blocklist / no-crawl gate refused the re-read
    RECHECK_FAILED = "recheck_failed"  # the fetch or parse failed — nothing is assumed


class DetectionOutcome(StrEnum):
    """What a detection produced for one linked PDP."""

    DRAFTED = "drafted"
    NO_LOADABLE_VERSION = "no_loadable_version"  # the PDP has no pristine/live body yet
    DRAFT_CAP_REACHED = "draft_cap_reached"  # 10 drafts already (spec 01 §4.3) — nothing discarded
    TURN_FAILED = "turn_failed"  # the editing turn failed safely; nothing was written
    NO_CHANGE_TO_BODY = "no_change_to_body"  # the candidate equals the live body — no noise


class DraftMode(StrEnum):
    """How the draft was produced."""

    SUPERSESSION = "supersession"  # surgical part-number swap + previous-numbers line
    FLESH_OUT = "flesh_out"  # a normal editing turn with the source as context


@dataclass(frozen=True)
class SourceCheck:
    """The result of re-reading one source: its current hash, extract, and an outcome code."""

    outcome: CheckOutcome
    content_hash: str | None = None
    normalized: NormalizedSource | None = None
    detail: str | None = None


@dataclass(frozen=True)
class DigestEntry:
    """One line of the run's single digest — ids, codes, and hashes only (D-023)."""

    watch_id: uuid.UUID
    source_id: uuid.UUID
    pdp_id: uuid.UUID
    outcome: DetectionOutcome
    mode: DraftMode
    draft_version_id: uuid.UUID | None = None
    judge_outcome: str | None = None
    previous_content_hash: str | None = None
    content_hash: str | None = None
    part_number_from: str | None = None
    part_number_to: str | None = None

    def as_payload(self) -> dict:
        return {
            "watch_id": str(self.watch_id),
            "source_id": str(self.source_id),
            "pdp_id": str(self.pdp_id),
            "outcome": self.outcome.value,
            "mode": self.mode.value,
            "draft_version_id": str(self.draft_version_id) if self.draft_version_id else None,
            "judge_outcome": self.judge_outcome,
            "previous_content_hash": self.previous_content_hash,
            "content_hash": self.content_hash,
            "part_number_from": self.part_number_from,
            "part_number_to": self.part_number_to,
        }


@dataclass(frozen=True)
class WatchCheck:
    """One watch's contribution to a run."""

    watch_id: uuid.UUID
    source_id: uuid.UUID
    outcome: CheckOutcome
    entries: tuple[DigestEntry, ...] = ()
    detail: str | None = None

    def as_payload(self) -> dict:
        return {
            "watch_id": str(self.watch_id),
            "source_id": str(self.source_id),
            "outcome": self.outcome.value,
            "detail": self.detail,
        }


@dataclass
class RunOutcome:
    """What one run did: the per-watch outcomes, the digest entries, and the row ids written."""

    run_id: uuid.UUID
    trigger: str
    checked: int = 0
    detections: int = 0
    notification_id: uuid.UUID | None = None
    checks: list[WatchCheck] = field(default_factory=list)
    entries: list[DigestEntry] = field(default_factory=list)

    @property
    def drafted_version_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(e.draft_version_id for e in self.entries if e.draft_version_id is not None)


# --- source ↔ PDP links ------------------------------------------------------------------------
def _source_or_raise(db: DbSession, store_id: uuid.UUID, source_id: uuid.UUID) -> ExternalSource:
    row = db.scalar(
        select(ExternalSource).where(
            ExternalSource.id == source_id, ExternalSource.store_id == store_id
        )
    )
    if row is None:
        raise WatchError(WatchReason.SOURCE_NOT_FOUND, detail=str(source_id))
    return row


def _pdp_or_raise(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> Pdp:
    """The PDP, **only** if this store owns it. Store is the tenant boundary, so a page belonging
    to another store is indistinguishable from one that does not exist."""
    row = db.scalar(select(Pdp).where(Pdp.id == pdp_id, Pdp.store_id == store_id))
    if row is None:
        raise WatchError(WatchReason.PDP_NOT_FOUND, detail=str(pdp_id))
    return row


def link_source_to_pdp(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
) -> SourcePdpLink:
    """Attach a source to a PDP (idempotent). Refuses a third source on the same page.

    ADR 0004 / spec 01 §16.1 connect **1–2** sources to a PDP; the cap is enforced here, where the
    count is knowable, rather than by a schema constraint that would also forbid re-linking.

    **Both** ends are checked against the caller's store: the source *and* the PDP. Validating only
    the source would let a member of one store attach their source to another store's page, and the
    watch would then read that page's body and write a draft row against it.
    """
    _source_or_raise(db, store_id, source_id)
    _pdp_or_raise(db, store_id, pdp_id)
    existing = db.scalar(
        select(SourcePdpLink).where(
            SourcePdpLink.store_id == store_id,
            SourcePdpLink.source_id == source_id,
            SourcePdpLink.pdp_id == pdp_id,
        )
    )
    if existing is not None:
        return existing
    current = db.scalars(
        select(SourcePdpLink).where(
            SourcePdpLink.store_id == store_id, SourcePdpLink.pdp_id == pdp_id
        )
    ).all()
    if len(current) >= MAX_SOURCES_PER_PDP:
        raise WatchError(WatchReason.TOO_MANY_SOURCES, detail=str(pdp_id))
    row = SourcePdpLink(store_id=store_id, source_id=source_id, pdp_id=pdp_id, linked_by=user_id)
    db.add(row)
    db.flush()
    return row


def unlink_source_from_pdp(
    db: DbSession, *, store_id: uuid.UUID, source_id: uuid.UUID, pdp_id: uuid.UUID
) -> bool:
    """Detach a source from a PDP. Returns whether a link was actually removed."""
    row = db.scalar(
        select(SourcePdpLink).where(
            SourcePdpLink.store_id == store_id,
            SourcePdpLink.source_id == source_id,
            SourcePdpLink.pdp_id == pdp_id,
        )
    )
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def linked_pdp_ids(
    db: DbSession, *, store_id: uuid.UUID, source_id: uuid.UUID
) -> tuple[uuid.UUID, ...]:
    """The PDPs a source is attached to, in link order."""
    rows = db.scalars(
        select(SourcePdpLink)
        .where(SourcePdpLink.store_id == store_id, SourcePdpLink.source_id == source_id)
        .order_by(SourcePdpLink.created_at, SourcePdpLink.id)
    ).all()
    return tuple(r.pdp_id for r in rows)


# --- watches ------------------------------------------------------------------------------------
def create_watch(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    user_id: uuid.UUID,
    preset: str,
    day_of_month: int = 1,
    anchor_month: int = 1,
    now: dt.datetime | None = None,
) -> SourceWatch:
    """Create (or re-place) the watch on a source. One watch per source; re-creating re-places it.

    ``now`` anchors the schedule — injectable so a test can place a watch in the past. The watch is
    seeded with the source's **current** content hash, which is why the very first tick on an
    unchanged source detects nothing.
    """
    source = _source_or_raise(db, store_id, source_id)
    try:
        resolved = WatchPreset(preset)
    except ValueError as exc:
        raise WatchError(WatchReason.UNKNOWN_PRESET, detail=str(preset)) from exc
    if not 1 <= int(day_of_month) <= 28 or not 1 <= int(anchor_month) <= 12:
        raise WatchError(
            WatchReason.INVALID_PLACEMENT, detail=f"day={day_of_month} month={anchor_month}"
        )

    anchored = now or dt.datetime.now(dt.UTC)
    row = db.scalar(
        select(SourceWatch).where(
            SourceWatch.store_id == store_id, SourceWatch.source_id == source_id
        )
    )
    if row is None:
        row = SourceWatch(
            store_id=store_id,
            source_id=source_id,
            preset=resolved.value,
            day_of_month=int(day_of_month),
            anchor_month=int(anchor_month),
            enabled=True,
            last_content_hash=source.content_hash,
            anchored_at=anchored,
            created_by=user_id,
        )
        db.add(row)
    else:
        row.preset = resolved.value
        row.day_of_month = int(day_of_month)
        row.anchor_month = int(anchor_month)
        row.enabled = True
        row.anchored_at = anchored
        row.last_checked_at = None
    db.flush()
    return row


def get_watch(db: DbSession, *, store_id: uuid.UUID, watch_id: uuid.UUID) -> SourceWatch:
    """One watch of this store, or :class:`WatchError`."""
    row = db.scalar(
        select(SourceWatch).where(SourceWatch.id == watch_id, SourceWatch.store_id == store_id)
    )
    if row is None:
        raise WatchError(WatchReason.WATCH_NOT_FOUND, detail=str(watch_id))
    return row


def list_watches(db: DbSession, *, store_id: uuid.UUID) -> tuple[SourceWatch, ...]:
    """This store's watches, in creation order."""
    return tuple(
        db.scalars(
            select(SourceWatch)
            .where(SourceWatch.store_id == store_id)
            .order_by(SourceWatch.created_at, SourceWatch.id)
        ).all()
    )


def set_watch_enabled(
    db: DbSession, *, store_id: uuid.UUID, watch_id: uuid.UUID, enabled: bool
) -> SourceWatch:
    """Pause or resume a watch without losing its placement or its last-seen hash."""
    row = get_watch(db, store_id=store_id, watch_id=watch_id)
    row.enabled = enabled
    db.flush()
    return row


def delete_watch(db: DbSession, *, store_id: uuid.UUID, watch_id: uuid.UUID) -> None:
    """Remove a watch. Its runs survive with ``watch_id`` nulled (the history is append-only)."""
    row = get_watch(db, store_id=store_id, watch_id=watch_id)
    db.delete(row)
    db.flush()


def due_watches(
    db: DbSession, *, store_id: uuid.UUID | None = None, now: dt.datetime
) -> tuple[SourceWatch, ...]:
    """Every **enabled** watch whose placed day has arrived at ``now`` — clock injected."""
    stmt = select(SourceWatch).where(SourceWatch.enabled.is_(True))
    if store_id is not None:
        stmt = stmt.where(SourceWatch.store_id == store_id)
    rows = db.scalars(stmt.order_by(SourceWatch.created_at, SourceWatch.id)).all()
    return tuple(
        r
        for r in rows
        if is_due(
            r.preset,
            day_of_month=r.day_of_month,
            anchor_month=r.anchor_month,
            now=now,
            last_checked_at=r.last_checked_at,
            anchored_at=r.anchored_at,
        )
    )


# --- re-reading a source -------------------------------------------------------------------------
def recheck_source(
    source: ExternalSource, fetcher: SourceFetcher, *, known_hash: str | None
) -> SourceCheck:
    """Re-read a source and compare its content hash against ``known_hash``.

    ``known_hash`` is *the watcher's* memory — :attr:`SourceWatch.last_content_hash`, not the source
    row's current hash. That distinction is the whole of change detection: the source row is
    refreshed whenever anything re-reads it, so comparing a fresh read against the row it just
    updated could never report a change. ``None`` means **pdpd has no record of ever having seen
    this source**, which is a change by definition; :func:`create_watch` seeds the hash precisely so
    a new watch's first tick is silent.

    A **URL** source is re-fetched — once, through the one fetch seam, after clearing the blocklist
    and no-crawl gates again (a domain blocklisted since the first ingest stops the next tick). A
    **spreadsheet or PDF** has no remote to re-read: pdpd holds the bytes the merchant uploaded, so
    the honest answer is :attr:`CheckOutcome.NOT_REMOTELY_CHECKABLE` — not a silent "unchanged" that
    would imply a check pdpd never performed. Re-uploading is how those sources change.
    """
    if source.kind != SourceKind.URL.value:
        return SourceCheck(
            outcome=CheckOutcome.NOT_REMOTELY_CHECKABLE, content_hash=source.content_hash
        )

    refusal = pre_fetch_url_refusal(source.origin)
    if refusal is not None:
        return SourceCheck(
            outcome=CheckOutcome.RECHECK_REFUSED,
            detail=refusal.reason.value if refusal.reason else None,
        )
    try:
        normalized = parse_web_source(source.origin, fetcher)
    except (IngestError, FetchError) as exc:
        reason = getattr(exc, "reason", None)
        return SourceCheck(
            outcome=CheckOutcome.RECHECK_FAILED,
            detail=reason.value if reason is not None else exc.__class__.__name__,
        )
    outcome = (
        CheckOutcome.UNCHANGED
        if known_hash is not None and normalized.content_hash == known_hash
        else CheckOutcome.CHANGED
    )
    return SourceCheck(outcome=outcome, content_hash=normalized.content_hash, normalized=normalized)


def _identifier_facts(payload: dict | None) -> dict[str, str]:
    """Every identifier-shaped fact in an extract, keyed by fact key."""
    return {
        fact.key: fact.value
        for fact in payload_facts(payload)
        if fact.is_identifier or canonical_id_for_label(fact.key) is not None
    }


def _superseded_pairs(
    before: dict | None, after: dict | None, bound_keys: frozenset[str]
) -> tuple[tuple[str, str], ...]:
    """(old, new) identifier values that changed — **only** for keys the user actually bound.

    An identifier the user never bound is not pdpd's business to swap into their copy, so a change
    there is a plain content change, not a supersession. With **nothing** bound there are no pairs
    at all: the strictness is deliberate, and it is the same rule unit 2 enforces on writes — pdpd
    acts on what the user designated, never on everything it happens to have read.
    """
    old = _identifier_facts(before)
    new = _identifier_facts(after)
    pairs = []
    for key, new_value in new.items():
        if key not in bound_keys:
            continue
        old_value = old.get(key)
        if old_value and new_value and old_value != new_value:
            pairs.append((old_value, new_value))
    return tuple(pairs)


def _defined_classes(db: DbSession, store_id: uuid.UUID, blobs: BlobStore) -> set[str]:
    """The store's current stylesheet classes, or an empty set when it has none.

    The editor refuses to open without a stylesheet because it cannot *preview*; a watch renders no
    preview, so a missing stylesheet must not stop a detection from being drafted. With no defined
    classes the emission bound admits only inline styles — the strictest reading, not a bypass.
    """
    template = db.scalar(
        select(CssTemplate)
        .where(CssTemplate.store_id == store_id)
        .order_by(CssTemplate.fetched_at.desc())
        .limit(1)
    )
    if template is None:
        return set()
    return extract_defined_classes(blobs.get(template.content_hash).decode("utf-8"))


# --- drafting -------------------------------------------------------------------------------------
def _draft_count(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> int:
    return len(editing_service.list_drafts(db, store_id=store_id, pdp_id=pdp_id))


def _save_draft(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    base_fields: dict,
    new_body: str,
    blobs: BlobStore,
    judge_report_id: uuid.UUID,
) -> PdpVersion:
    """Fork the candidate into an append-only ``kind=draft`` version, judge report attached.

    The same content-addressing and blob spill any version gets (``pdp_version`` is append-only, so
    the judge-report link is set at INSERT, exactly as the publish path does).
    """
    logical = {**base_fields, _BODY_FIELD: new_body}
    digest = content_hash(logical)
    inline_body, body_blob_ref = maybe_spill(new_body.encode("utf-8"), blobs)
    stored = dict(logical)
    if body_blob_ref is not None:
        stored.pop(_BODY_FIELD, None)
    draft = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=digest,
        fields=stored,
        body_blob_ref=body_blob_ref,
        kind="draft",
        provenance="pdpd_push",
        created_by=user_id,
        judge_report_ref=judge_report_id,
    )
    db.add(draft)
    db.flush()
    return draft


def _draft_for_pdp(
    db: DbSession,
    *,
    watch: SourceWatch,
    pdp_id: uuid.UUID,
    pairs: tuple[tuple[str, str], ...],
    gateway: ModelGateway,
    blobs: BlobStore,
    previous_hash: str | None,
    new_hash: str | None,
) -> DigestEntry:
    """Produce one draft for one linked PDP — surgical when superseded, a normal turn otherwise."""
    store_id = watch.store_id
    base = editing_service.loadable_version(db, pdp_id, store_id=store_id)
    if base is None:
        return DigestEntry(
            watch_id=watch.id,
            source_id=watch.source_id,
            pdp_id=pdp_id,
            outcome=DetectionOutcome.NO_LOADABLE_VERSION,
            mode=DraftMode.FLESH_OUT,
            previous_content_hash=previous_hash,
            content_hash=new_hash,
        )

    base_fields = version_queries.rehydrate_fields(base, blobs)
    live_body = str(base_fields.get(_BODY_FIELD, ""))

    mode = DraftMode.FLESH_OUT
    candidate = live_body
    from_number: str | None = None
    to_number: str | None = None

    # 1. Supersession first: a bound identifier that changed gets the surgical swap, never a
    #    wholesale re-write. Only if the page never mentions the old number do we fall through.
    for old, new in pairs:
        result = supersede_part_number(candidate, old=old, new=new)
        if result.changed:
            candidate = result.body
            mode = DraftMode.SUPERSESSION
            from_number, to_number = old, new

    # 2. Otherwise the ordinary loop, with the bound source as context.
    if mode is DraftMode.FLESH_OUT:
        facts = fleshout_service.bound_facts(db, store_id=store_id, source_id=watch.source_id)
        assembled = assemble_session_prompt(
            db,
            store_id=store_id,
            user_id=watch.created_by,
            turn_prompt=fleshout_service.build_fleshout_prompt(facts),
        )
        turn = fleshout_service.flesh_out_body(
            live_body,
            facts,
            gateway,
            assembled=assembled,
            defined_classes=_defined_classes(db, store_id, blobs),
        )
        if not turn.applied or turn.new_body is None:
            return DigestEntry(
                watch_id=watch.id,
                source_id=watch.source_id,
                pdp_id=pdp_id,
                outcome=DetectionOutcome.TURN_FAILED,
                mode=mode,
                previous_content_hash=previous_hash,
                content_hash=new_hash,
            )
        candidate = turn.new_body

    if candidate == live_body:
        return DigestEntry(
            watch_id=watch.id,
            source_id=watch.source_id,
            pdp_id=pdp_id,
            outcome=DetectionOutcome.NO_CHANGE_TO_BODY,
            mode=mode,
            previous_content_hash=previous_hash,
            content_hash=new_hash,
        )

    if _draft_count(db, store_id, pdp_id) >= editing_service.DRAFT_CAP:
        # Never discard a merchant's draft on their behalf (spec 01 §4.3 makes that a human act).
        return DigestEntry(
            watch_id=watch.id,
            source_id=watch.source_id,
            pdp_id=pdp_id,
            outcome=DetectionOutcome.DRAFT_CAP_REACHED,
            mode=mode,
            previous_content_hash=previous_hash,
            content_hash=new_hash,
        )

    # 3. M3 — the deterministic preservation judge, over the same (original, candidate) pair any
    #    edit is judged on. A hard finding does not suppress the draft (a draft is not a publish);
    #    it rides in the digest so the merchant reviews it before approving.
    verdict = judge_tier1(live_body, candidate)
    report_id = uuid.uuid4()
    draft = _save_draft(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        user_id=watch.created_by,
        base_fields=base_fields,
        new_body=candidate,
        blobs=blobs,
        judge_report_id=report_id,
    )
    judge_service.persist_verdict(
        db, store_id=store_id, version_id=draft.id, verdict=verdict, report_id=report_id
    )
    return DigestEntry(
        watch_id=watch.id,
        source_id=watch.source_id,
        pdp_id=pdp_id,
        outcome=DetectionOutcome.DRAFTED,
        mode=mode,
        draft_version_id=draft.id,
        judge_outcome=verdict.outcome,
        previous_content_hash=previous_hash,
        content_hash=new_hash,
        part_number_from=from_number,
        part_number_to=to_number,
    )


def _refresh_source(db: DbSession, source: ExternalSource, normalized: NormalizedSource) -> bool:
    """Adopt the freshly-read extract onto the source row. Returns whether it was adopted.

    The row is the store's *current* view of that source, and unit 2's bindings reference it by id,
    so a change updates it in place rather than orphaning them onto a new row. The **previous** hash
    is not lost: it rides in the watch run and in every digest entry, which is where the provenance
    of a detection belongs. A hash already held by a different source row of the same store (the
    ``(store_id, content_hash)`` unique key) is left alone rather than raising.
    """
    clash = db.scalar(
        select(ExternalSource).where(
            ExternalSource.store_id == source.store_id,
            ExternalSource.content_hash == normalized.content_hash,
            ExternalSource.id != source.id,
        )
    )
    if clash is not None:
        return False
    source.content_hash = normalized.content_hash
    source.extractor = normalized.extractor.value
    source.payload = normalized_to_payload(normalized)
    db.flush()
    return True


# --- the run --------------------------------------------------------------------------------------
def run_watches(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    watches: tuple[SourceWatch, ...],
    now: dt.datetime,
    gateway: ModelGateway,
    blobs: BlobStore,
    fetcher: SourceFetcher,
    trigger: str = "scheduled",
) -> RunOutcome:
    """Run the watch path over ``watches`` and record **one** run plus at most one digest.

    Clock-injected throughout (``now`` is never read from the system here), so a test drives a year
    of ticks. Does **not** commit — the caller owns the transaction, like every other service here.
    """
    checks: list[WatchCheck] = []
    entries: list[DigestEntry] = []

    for watch in watches:
        source = db.get(ExternalSource, watch.source_id)
        if source is None or source.store_id != store_id:  # pragma: no cover - FK makes this rare
            continue
        previous_hash = watch.last_content_hash
        check = recheck_source(source, fetcher, known_hash=previous_hash)

        if check.outcome is not CheckOutcome.CHANGED:
            # Unchanged (or un-re-readable): the tick still counts as checked, and nothing else
            # happens — no draft, no digest entry, no notification. A *failed* or *refused* re-read
            # also advances the schedule rather than retrying on every scheduler tick: ADR 0004's
            # courtesy posture says a site that would not serve pdpd today should not be asked again
            # tomorrow. The outcome code rides in the run's payload, so the failure is visible.
            watch.last_checked_at = now
            db.flush()
            checks.append(
                WatchCheck(
                    watch_id=watch.id,
                    source_id=watch.source_id,
                    outcome=check.outcome,
                    detail=check.detail,
                )
            )
            continue

        assert check.normalized is not None  # CHANGED implies a parsed extract
        before_payload = dict(source.payload or {})
        _refresh_source(db, source, check.normalized)
        bound_keys = frozenset(
            f.source_key
            for f in fleshout_service.bound_facts(db, store_id=store_id, source_id=watch.source_id)
        )
        pairs = _superseded_pairs(before_payload, source.payload, bound_keys)

        watch_entries = [
            _draft_for_pdp(
                db,
                watch=watch,
                pdp_id=pdp_id,
                pairs=pairs,
                gateway=gateway,
                blobs=blobs,
                previous_hash=previous_hash,
                new_hash=check.content_hash,
            )
            for pdp_id in linked_pdp_ids(db, store_id=store_id, source_id=watch.source_id)
        ]
        watch.last_content_hash = check.content_hash
        watch.last_checked_at = now
        db.flush()

        entries.extend(watch_entries)
        checks.append(
            WatchCheck(
                watch_id=watch.id,
                source_id=watch.source_id,
                outcome=CheckOutcome.CHANGED,
                entries=tuple(watch_entries),
            )
        )

    detections = sum(1 for c in checks if c.outcome is CheckOutcome.CHANGED)

    notification: Notification | None = None
    if entries:
        # One digest per run, never one per page (spec 01 §13). Machine-readable entries only.
        notification = Notification(
            store_id=store_id,
            kind="watch_digest",
            payload={
                "trigger": trigger,
                "ran_at": now.isoformat(),
                # The denominator the digest quotes ("N changes across M checked"): the number of
                # sources this run actually re-read. Carried here so the client renders a *measured*
                # count, not a placeholder zero (D-024).
                "checked": len(checks),
                "detections": detections,
                "entries": [e.as_payload() for e in entries],
            },
        )
        db.add(notification)
        db.flush()

    run = WatchRun(
        store_id=store_id,
        watch_id=watches[0].id if len(watches) == 1 else None,
        trigger=trigger,
        ran_at=now,
        checked=len(checks),
        detections=detections,
        notification_id=notification.id if notification is not None else None,
        payload={"checks": [c.as_payload() for c in checks]},
    )
    db.add(run)
    db.flush()

    return RunOutcome(
        run_id=run.id,
        trigger=trigger,
        checked=len(checks),
        detections=detections,
        notification_id=notification.id if notification is not None else None,
        checks=checks,
        entries=entries,
    )
