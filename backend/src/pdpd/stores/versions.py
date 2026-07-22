"""The version store answering the product's questions (ADR 0002, spec 01 §10, issue #55).

M3 committed published rows into the append-only store; this module is the store *in anger* —
the query layer the Version Manager, revert, the diff view, and every metrics baseline sit on.
Everything here is **read-mostly and adapter-free**: no function reaches a platform, so the whole
module is safe on the editor's sandboxed path.

* :func:`pdp_history` — every version of one PDP, newest first (spec 01 §10's dropdown).
* :func:`version_live_at` — *what was live on this page at time T*, resolved off the
  ``live_from``/``live_until`` chain. Exactly one version, or none.
* :func:`bulk_run_versions` / :func:`bulk_run_summary` — *what changed in this bulk run*, via the
  first-class ``bulk_run_id`` grouping that makes a run one revertable unit.
* :func:`diff_versions` — a field-scoped, text-level diff of any version pair, produced by the
  **same primitive the publish path files** (:func:`pdpd.db.version_store.unified_diff_text`), so
  a re-derived diff is byte-for-byte the stored artifact.
* :func:`tag_version` / :func:`untag_version` / :func:`list_tags` — tag semantics as a *named
  pointer*. A version is immutable, so tagging never touches it.
* :func:`capture_baseline` — the pristine original, captured once per PDP and kept forever.

**Scale (spec 02 §4).** Nothing here may be O(catalog) or O(all-versions-in-store): every
interactive query is anchored on an indexed equality (``pdp_id``, or ``store_id`` +
``bulk_run_id``) and the component suite asserts the shapes with EXPLAIN on a seeded corpus.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.version_tag import VersionTag
from pdpd.db.models.versions import PdpVersion
from pdpd.db.version_store import (
    BODY_FIELD,
    content_hash,
    load_fields,
    store_fields,
    unified_diff_text,
)
from pdpd.seams.blobstore import BlobStore

__all__ = [
    "LIVE_KINDS",
    "MAX_TAG_LENGTH",
    "VersionNotFoundError",
    "InvalidTagNameError",
    "TagNotFoundError",
    "VersionSummary",
    "FieldDiff",
    "VersionDiff",
    "BulkRunSummary",
    "ChangedProduct",
    "BaselineCapture",
    "changed_products",
    "count_changed_products",
    "rehydrate_fields",
    "get_version",
    "pdp_history",
    "version_live_at",
    "live_version",
    "bulk_run_versions",
    "bulk_run_summary",
    "diff_versions",
    "tag_version",
    "untag_version",
    "list_tags",
    "version_for_tag",
    "baseline_for",
    "has_baseline",
    "capture_baseline",
]

#: Version kinds that participate in the live/temporal chain. Drafts are saved directions, never
#: something that was ever live on a storefront, so they are excluded from every temporal answer.
#: Public because it is also the definition of a **legal revert target**
#: (:func:`pdpd.stores.revert.revert_pdp_to_version`): reverting is a return to something that
#: was live, so the set of things you can revert to is exactly the set of kinds that were.
LIVE_KINDS = ("baseline", "published")

MAX_TAG_LENGTH = 64
# Deliberately conservative: a tag is a user-facing label that ends up in URLs and CLI output.
_TAG_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\- ]{0,63}$")


class VersionNotFoundError(Exception):
    """The version does not exist, or does not belong to this store."""


class InvalidTagNameError(Exception):
    """A tag name that is blank, over-long, or carries characters pdpd will not accept."""


class TagNotFoundError(Exception):
    """No tag by that name on this PDP."""


# --- read shapes -----------------------------------------------------------------------------
@dataclass(frozen=True)
class VersionSummary:
    """One version as the product shows it — history lines, dropdown entries, run listings."""

    version_id: uuid.UUID
    store_id: uuid.UUID
    pdp_id: uuid.UUID
    kind: str
    provenance: str
    content_hash: str
    live_from: dt.datetime
    live_until: dt.datetime | None
    bulk_run_id: uuid.UUID | None
    revert_of_version_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: dt.datetime
    spilled: bool
    tags: tuple[str, ...] = ()

    @property
    def is_live(self) -> bool:
        """True while this version is the one on the storefront (its validity is still open)."""
        return self.live_until is None and self.kind in LIVE_KINDS


@dataclass(frozen=True)
class FieldDiff:
    """One mapped field's before/after and its unified text diff."""

    field: str
    before: str
    after: str
    unified: str

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass(frozen=True)
class VersionDiff:
    """A version pair's field-scoped diff — only the fields that actually differ carry a diff."""

    from_version_id: uuid.UUID
    to_version_id: uuid.UUID
    fields: tuple[FieldDiff, ...]

    @property
    def changed_fields(self) -> tuple[str, ...]:
        return tuple(f.field for f in self.fields if f.changed)

    @property
    def is_empty(self) -> bool:
        """True when the two versions carry identical content (the content hashes agree)."""
        return not self.changed_fields

    def for_field(self, field: str) -> FieldDiff | None:
        return next((f for f in self.fields if f.field == field), None)


@dataclass(frozen=True)
class BulkRunSummary:
    """A bulk run as one unit: which pages it touched, how many versions, and its time span."""

    bulk_run_id: uuid.UUID
    store_id: uuid.UUID
    version_count: int
    pdp_ids: tuple[uuid.UUID, ...]
    first_at: dt.datetime | None
    last_at: dt.datetime | None

    @property
    def pdp_count(self) -> int:
        return len(self.pdp_ids)


@dataclass(frozen=True)
class ChangedProduct:
    """One line of the Version Manager's list — a product **pdpd has actually changed**.

    "Changed" is a fact about the version store, not about the catalog: a page qualifies once it
    carries at least one ``published`` version, whichever way that version got there (a pdpd push,
    a verified paste, or a revert). A page pdpd only ever *read* — baseline captured, nothing
    published — is not on this list, which is exactly spec 01 §10's "only products pdpd has
    changed since account inception".
    """

    pdp_id: uuid.UUID
    sku: str | None
    title: str | None
    url: str | None
    #: Published versions on this page — the "change count" column.
    change_count: int
    first_changed_at: dt.datetime
    last_changed_at: dt.datetime
    #: The version on the storefront right now. ``None`` would mean a broken temporal chain, so
    #: the surface treats it as "unknown" rather than pretending the newest row is live.
    live_version_id: uuid.UUID | None
    live_since: dt.datetime | None


@dataclass(frozen=True)
class BaselineCapture:
    """The outcome of :func:`capture_baseline` — the row, and whether *this* call created it."""

    version: PdpVersion
    created: bool


# --- helpers ---------------------------------------------------------------------------------
def rehydrate_fields(version: PdpVersion, blobs: BlobStore) -> dict:
    """A version's logical field payloads, with a spilled body transparently pulled back inline.

    The single read path for version content: whether the body sits in the JSONB column or in the
    blob store is invisible above this line (spec 02 §4).
    """
    return load_fields(version.fields, version.body_blob_ref, blobs)


def _summarize(version: PdpVersion, tags: tuple[str, ...] = ()) -> VersionSummary:
    return VersionSummary(
        version_id=version.id,
        store_id=version.store_id,
        pdp_id=version.pdp_id,
        kind=version.kind,
        provenance=version.provenance,
        content_hash=version.content_hash,
        live_from=version.live_from,
        live_until=version.live_until,
        bulk_run_id=version.bulk_run_id,
        revert_of_version_id=version.revert_of_version_id,
        created_by=version.created_by,
        created_at=version.created_at,
        spilled=version.body_blob_ref is not None,
        tags=tags,
    )


def _tags_by_version(
    db: DbSession, version_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, ...]]:
    """Every tag pointing at any of ``version_ids``, one indexed query — never N+1."""
    if not version_ids:
        return {}
    rows = db.scalars(
        select(VersionTag).where(VersionTag.version_id.in_(version_ids)).order_by(VersionTag.name)
    )
    out: dict[uuid.UUID, list[str]] = {}
    for row in rows:
        out.setdefault(row.version_id, []).append(row.name)
    return {k: tuple(v) for k, v in out.items()}


def get_version(db: DbSession, *, store_id: uuid.UUID, version_id: uuid.UUID) -> PdpVersion:
    """Load one version, enforcing the store tenancy boundary (ADR 0002's fourth invariant)."""
    version = db.get(PdpVersion, version_id)
    if version is None or version.store_id != store_id:
        raise VersionNotFoundError(f"no version {version_id} in this store")
    return version


# --- per-PDP history -------------------------------------------------------------------------
def pdp_history(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    include_drafts: bool = True,
    limit: int | None = None,
    offset: int = 0,
) -> list[VersionSummary]:
    """Every version of one PDP, **newest first** — the Version Manager's dropdown (spec 01 §10).

    History is per-PDP by ruling (ADR 0002, summary 01 §4.7 R7), which is also what keeps it
    cheap: the query is an equality on the indexed ``pdp_id`` with a ``live_from`` ordering the
    index already provides — never a scan of the store's versions.
    """
    stmt = select(PdpVersion).where(PdpVersion.store_id == store_id, PdpVersion.pdp_id == pdp_id)
    if not include_drafts:
        stmt = stmt.where(PdpVersion.kind.in_(LIVE_KINDS))
    stmt = stmt.order_by(
        PdpVersion.live_from.desc(), PdpVersion.created_at.desc(), PdpVersion.id.desc()
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)

    versions = list(db.scalars(stmt))
    tags = _tags_by_version(db, [v.id for v in versions])
    return [_summarize(v, tags.get(v.id, ())) for v in versions]


# --- temporal: what was live at T ------------------------------------------------------------
def version_live_at(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, at: dt.datetime
) -> VersionSummary | None:
    """*What was live on this page at ``at``* — the temporal chain's whole point (ADR 0002).

    Validity is **half-open**: a version covers ``live_from <= at < live_until``, so an instant at
    which one version closes and its successor opens resolves to exactly one row — the successor.
    Drafts never participate (they were never on a storefront). Returns ``None`` for an instant
    before the baseline was captured, which is the honest answer: pdpd did not know the page yet.

    Ordering by ``live_from`` descending and taking one makes the answer robust even if a chain
    were ever written with an overlap: the most recently opened version wins, which is the one a
    visitor would have seen.
    """
    at = _as_utc(at)
    version = db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.store_id == store_id,
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind.in_(LIVE_KINDS),
            PdpVersion.live_from <= at,
            (PdpVersion.live_until.is_(None)) | (PdpVersion.live_until > at),
        )
        .order_by(PdpVersion.live_from.desc(), PdpVersion.created_at.desc())
        .limit(1)
    )
    if version is None:
        return None
    return _summarize(version, _tags_by_version(db, [version.id]).get(version.id, ()))


def live_version(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> VersionSummary | None:
    """The version live on the page **right now** (the open link in the temporal chain)."""
    version = db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.store_id == store_id,
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind.in_(LIVE_KINDS),
            PdpVersion.live_until.is_(None),
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )
    if version is None:
        return None
    return _summarize(version, _tags_by_version(db, [version.id]).get(version.id, ()))


# --- the Version Manager's list: products pdpd has changed -------------------------------------
def _changed_counts(store_id: uuid.UUID):
    """The aggregate behind the list: per PDP, how many published versions and when.

    Anchored on ``(store_id, kind)`` equality so the grouping rides the
    ``ix_pdp_version_store_kind_pdp`` index rather than sweeping every version in the store — the
    list is an interactive path, and spec 02 §4 forbids an O(all-versions) scan on one.
    """
    return (
        select(
            PdpVersion.pdp_id.label("pdp_id"),
            func.count().label("change_count"),
            func.min(PdpVersion.live_from).label("first_changed_at"),
            func.max(PdpVersion.live_from).label("last_changed_at"),
        )
        .where(PdpVersion.store_id == store_id, PdpVersion.kind == "published")
        .group_by(PdpVersion.pdp_id)
        .subquery()
    )


def _search_filter(stmt, q: str | None):
    """Omnibox-adjacent search *within the list* (design 04 §D) — SKU, title, or URL."""
    if not q or not q.strip():
        return stmt
    needle = f"%{q.strip()}%"
    return stmt.where(
        Pdp.sku.ilike(needle) | Pdp.title.ilike(needle) | Pdp.url.ilike(needle),
    )


def count_changed_products(db: DbSession, *, store_id: uuid.UUID, q: str | None = None) -> int:
    """How many products qualify — the paging total, so the table can say "of N"."""
    counts = _changed_counts(store_id)
    stmt = select(func.count()).select_from(Pdp).join(counts, Pdp.id == counts.c.pdp_id)
    return int(db.scalar(_search_filter(stmt, q)) or 0)


def changed_products(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ChangedProduct]:
    """Products pdpd has changed since account inception, most recently changed first.

    This is the Version Manager's whole list (spec 01 §10, design 04 §D). Note what it is *not*:
    a catalog listing filtered down. The version store is the source — a page appears here because
    pdpd published something to it, so the list can never claim a change pdpd has no record of.

    Paged, and deliberately so: see :func:`changed_product` for fetching a single row by id, which
    is what a hand-off pointing at one page needs.
    """
    counts = _changed_counts(store_id)
    stmt = (
        select(Pdp, counts.c.change_count, counts.c.first_changed_at, counts.c.last_changed_at)
        .join(counts, Pdp.id == counts.c.pdp_id)
        .where(Pdp.store_id == store_id)
    )
    stmt = _search_filter(stmt, q)
    stmt = stmt.order_by(counts.c.last_changed_at.desc(), Pdp.id).limit(limit).offset(offset)
    return _hydrate_changed(db, store_id=store_id, rows=list(db.execute(stmt)))


def changed_product(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID
) -> ChangedProduct | None:
    """One line of that same list, **by id** — the row a hand-off is pointing at.

    The list is paged and sorted most-recently-changed-first, so a page a merchant followed a link
    to (from an attributed metric, say) is frequently *not* on the first page. Without this, a
    surface that promised "open this page's history" could only land them back on the list. It is
    the same aggregate and the same membership rule as :func:`changed_products` — a page pdpd has
    never published to answers ``None``, not an invented row.
    """
    counts = _changed_counts(store_id)
    stmt = (
        select(Pdp, counts.c.change_count, counts.c.first_changed_at, counts.c.last_changed_at)
        .join(counts, Pdp.id == counts.c.pdp_id)
        .where(Pdp.store_id == store_id, Pdp.id == pdp_id)
    )
    rows = _hydrate_changed(db, store_id=store_id, rows=list(db.execute(stmt)))
    return rows[0] if rows else None


def _hydrate_changed(db: DbSession, *, store_id: uuid.UUID, rows: list) -> list[ChangedProduct]:
    """Attach the live version to each aggregate row and shape the result.

    The live-version lookup is a **second, bounded query** over just these rows rather than a
    correlated subquery per row: it is one indexed ``IN`` probe, and it keeps the aggregate above
    a plain group-by that the index can serve.
    """
    if not rows:
        return []

    pdp_ids = [row[0].id for row in rows]
    live_rows = db.execute(
        select(PdpVersion.pdp_id, PdpVersion.id, PdpVersion.live_from).where(
            PdpVersion.store_id == store_id,
            PdpVersion.pdp_id.in_(pdp_ids),
            PdpVersion.kind.in_(LIVE_KINDS),
            PdpVersion.live_until.is_(None),
        )
    )
    live: dict[uuid.UUID, tuple[uuid.UUID, dt.datetime]] = {}
    for pdp_id, version_id, live_from in live_rows:
        # A well-formed chain has exactly one open version per page; if two were ever open, the
        # most recently opened is the one a visitor would be seeing.
        current = live.get(pdp_id)
        if current is None or live_from > current[1]:
            live[pdp_id] = (version_id, live_from)

    return [
        ChangedProduct(
            pdp_id=pdp.id,
            sku=pdp.sku,
            title=pdp.title,
            url=pdp.url,
            change_count=int(change_count),
            first_changed_at=first_at,
            last_changed_at=last_at,
            live_version_id=live.get(pdp.id, (None, None))[0],
            live_since=live.get(pdp.id, (None, None))[1],
        )
        for pdp, change_count, first_at, last_at in rows
    ]


# --- bulk-run grouping -----------------------------------------------------------------------
def bulk_run_versions(
    db: DbSession, *, store_id: uuid.UUID, bulk_run_id: uuid.UUID
) -> list[VersionSummary]:
    """*What changed in this bulk run* — every version the run appended, page by page.

    ``bulk_run_id`` is a first-class grouping precisely so a run is one revertable unit (ADR
    0002): this is the query a full-run revert enumerates.
    """
    versions = list(
        db.scalars(
            select(PdpVersion)
            .where(PdpVersion.store_id == store_id, PdpVersion.bulk_run_id == bulk_run_id)
            .order_by(PdpVersion.pdp_id, PdpVersion.live_from.desc())
        )
    )
    tags = _tags_by_version(db, [v.id for v in versions])
    return [_summarize(v, tags.get(v.id, ())) for v in versions]


def bulk_run_summary(
    db: DbSession, *, store_id: uuid.UUID, bulk_run_id: uuid.UUID
) -> BulkRunSummary:
    """The run's shape at a glance — pages touched, versions appended, and when it ran."""
    versions = bulk_run_versions(db, store_id=store_id, bulk_run_id=bulk_run_id)
    # ``dict.fromkeys`` preserves the pdp_id ordering the query already established.
    pdp_ids = tuple(dict.fromkeys(v.pdp_id for v in versions))
    stamps = sorted(v.created_at for v in versions)
    return BulkRunSummary(
        bulk_run_id=bulk_run_id,
        store_id=store_id,
        version_count=len(versions),
        pdp_ids=pdp_ids,
        first_at=stamps[0] if stamps else None,
        last_at=stamps[-1] if stamps else None,
    )


# --- version-pair diff -----------------------------------------------------------------------
def diff_versions(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    from_version_id: uuid.UUID,
    to_version_id: uuid.UUID,
    blobs: BlobStore,
    fields: tuple[str, ...] | None = None,
) -> VersionDiff:
    """A field-scoped, text-level diff of any two versions of a PDP.

    Both sides are rehydrated first, so a body that spilled to the blob store diffs exactly like
    an inline one — the threshold is invisible here. Each field's diff comes from the same
    primitive the publish path files to ``diff_ref``, so re-deriving a publish's diff reproduces
    the stored artifact byte-for-byte.

    ``fields`` restricts the comparison; by default every field present on either side is
    compared and only the ones that differ are returned.
    """
    before = get_version(db, store_id=store_id, version_id=from_version_id)
    after = get_version(db, store_id=store_id, version_id=to_version_id)
    if before.pdp_id != after.pdp_id:
        raise VersionNotFoundError("cannot diff versions of two different PDPs")

    before_fields = rehydrate_fields(before, blobs)
    after_fields = rehydrate_fields(after, blobs)

    names = (
        tuple(fields)
        if fields is not None
        # The body first (it is what the user came to see), then the rest alphabetically.
        else tuple(
            sorted(
                set(before_fields) | set(after_fields),
                key=lambda n: (n != BODY_FIELD, n),
            )
        )
    )

    diffs = []
    for name in names:
        old = _as_text(before_fields.get(name, ""))
        new = _as_text(after_fields.get(name, ""))
        if old == new:
            continue
        diffs.append(
            FieldDiff(field=name, before=old, after=new, unified=unified_diff_text(old, new))
        )
    return VersionDiff(from_version_id=before.id, to_version_id=after.id, fields=tuple(diffs))


def _as_text(value: object) -> str:
    """Render a field payload as the text the diff operates on (lists become one item per line)."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v) for v in value)
    return str(value)


# --- tags ------------------------------------------------------------------------------------
def _validate_tag_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise InvalidTagNameError("a tag needs a name")
    if len(cleaned) > MAX_TAG_LENGTH:
        raise InvalidTagNameError(f"a tag name is at most {MAX_TAG_LENGTH} characters")
    if not _TAG_NAME.match(cleaned):
        raise InvalidTagNameError(
            "a tag name starts with a letter or digit and uses only letters, digits, "
            "spaces, '.', '_' and '-'"
        )
    return cleaned


def tag_version(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    version_id: uuid.UUID,
    name: str,
    user_id: uuid.UUID | None = None,
) -> VersionTag:
    """Point the tag ``name`` at ``version_id`` — creating it, or **moving** an existing one.

    Tag names are unique per PDP, and re-tagging moves the pointer: the version it used to name is
    completely untouched (it is immutable, and still in history). That is the whole reason a tag
    is a row of its own rather than a column on ``pdp_version``.
    """
    cleaned = _validate_tag_name(name)
    version = get_version(db, store_id=store_id, version_id=version_id)

    existing = db.scalar(
        select(VersionTag).where(VersionTag.pdp_id == version.pdp_id, VersionTag.name == cleaned)
    )
    if existing is not None:
        existing.version_id = version.id
        existing.updated_at = _now()
        db.flush()
        return existing

    tag = VersionTag(
        store_id=store_id,
        pdp_id=version.pdp_id,
        version_id=version.id,
        name=cleaned,
        created_by=user_id,
    )
    db.add(tag)
    db.flush()
    return tag


def untag_version(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, name: str) -> None:
    """Remove a tag. The version it named is untouched — deleting a label deletes no history."""
    cleaned = (name or "").strip()
    tag = db.scalar(
        select(VersionTag).where(
            VersionTag.store_id == store_id,
            VersionTag.pdp_id == pdp_id,
            VersionTag.name == cleaned,
        )
    )
    if tag is None:
        raise TagNotFoundError(f"no tag {cleaned!r} on this PDP")
    db.delete(tag)
    db.flush()


def list_tags(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> list[VersionTag]:
    """This PDP's tags, alphabetically."""
    return list(
        db.scalars(
            select(VersionTag)
            .where(VersionTag.store_id == store_id, VersionTag.pdp_id == pdp_id)
            .order_by(VersionTag.name)
        )
    )


def version_for_tag(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, name: str
) -> VersionSummary:
    """Resolve a tag to the version it currently points at."""
    cleaned = (name or "").strip()
    tag = db.scalar(
        select(VersionTag).where(
            VersionTag.store_id == store_id,
            VersionTag.pdp_id == pdp_id,
            VersionTag.name == cleaned,
        )
    )
    if tag is None:
        raise TagNotFoundError(f"no tag {cleaned!r} on this PDP")
    version = get_version(db, store_id=store_id, version_id=tag.version_id)
    return _summarize(version, (tag.name,))


# --- baseline capture ------------------------------------------------------------------------
def baseline_for(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> PdpVersion | None:
    """This PDP's pristine original, if it has been captured. At most one exists, ever."""
    return db.scalar(
        select(PdpVersion).where(
            PdpVersion.store_id == store_id,
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind == "baseline",
        )
    )


def has_baseline(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> bool:
    return baseline_for(db, store_id=store_id, pdp_id=pdp_id) is not None


def capture_baseline(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    fields: dict,
    blobs: BlobStore,
    user_id: uuid.UUID | None = None,
    captured_at: dt.datetime | None = None,
) -> BaselineCapture:
    """Capture the pristine original as ``kind=baseline`` — **once per PDP, ever** (issue #55).

    This is FR-7's dependency and it runs on **every tier**: the metrics baseline is captured at
    first edit, before anything publishes, because the pristine page is irreplaceable — once
    pdpd has written to the storefront the original is gone from the platform forever.

    **Idempotency is structural, not advisory.** A partial unique index
    (``uq_pdp_version_one_baseline``) forbids a second baseline row for a PDP, so this function
    cannot create a duplicate even if two first-edits race: the loser catches the unique
    violation inside a savepoint, re-reads the winner's row, and returns it with
    ``created=False``. A caller can therefore invoke this on every edit path without checking.

    The captured body spills to the blob seam over the threshold exactly like any version, and
    ``live_from`` opens the temporal chain — the baseline is *live* until a publish closes it,
    which is what makes "what was live at T" answerable for the whole history of the page.
    """
    existing = baseline_for(db, store_id=store_id, pdp_id=pdp_id)
    if existing is not None:
        return BaselineCapture(version=existing, created=False)

    stored, body_blob_ref, digest = store_fields(dict(fields), blobs)
    baseline = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=digest,
        fields=stored,
        body_blob_ref=body_blob_ref,
        kind="baseline",
        # The pristine original is not a pdpd authoring act; ``kind=baseline`` is what carries
        # that meaning. Provenance records the mechanism that put the row here.
        provenance="pdpd_push",
        live_from=captured_at or _now(),
        created_by=user_id,
    )
    try:
        with db.begin_nested():  # savepoint: a losing race must not poison the outer transaction
            db.add(baseline)
            db.flush()
    except IntegrityError:
        winner = baseline_for(db, store_id=store_id, pdp_id=pdp_id)
        if winner is None:  # a different constraint failed — that is not ours to swallow
            raise
        return BaselineCapture(version=winner, created=False)
    return BaselineCapture(version=baseline, created=True)


def baseline_content_hash(fields: dict) -> str:
    """The content address a baseline capture of ``fields`` would carry (without writing it)."""
    return content_hash(dict(fields))


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _as_utc(value: dt.datetime) -> dt.datetime:
    """Treat a naive instant as UTC — the store's timestamps are all timezone-aware."""
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)
