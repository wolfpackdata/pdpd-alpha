"""The editor session service — load a PDP, run NL turns, undo, save-as-draft (spec 01 §4).

The backend of the core editing loop. Everything here is **sandboxed** by construction: the only
collaborators are the version store, the blob seam (read), the CSS service (read), the context
service, and the model-gateway **stub** — *no adapter is imported*, so no editor path can reach a
store (the sandbox guarantee, verified by test).

* :func:`load_pdp` — the load-PDP endpoint's engine: the pristine/live version's body, the
  session's one loaded stylesheet (``PreviewBlocked`` without one), both context layers, and the
  greyed-media placeholder state; it creates or resumes the session's WIP.
* :func:`apply_turn` — one NL turn: run the pipeline (:mod:`pdpd.ai.editing`), and **on success
  overwrite** the WIP body while pushing the prior body onto the undo stack; **on any failure
  leave the WIP unchanged** (spec 01 §4 failure mode).
* :func:`undo` — pop the last turn (empty stack → says so, spec 01 §4).
* :func:`save_as_draft` — fork the current WIP into a ``pdp_version`` (``kind=draft``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.ai import editing as turn_engine
from pdpd.ai.editing import TurnResult
from pdpd.ai.fence_mask import extract_defined_classes
from pdpd.ai.prompt_assembly import assemble_session_prompt
from pdpd.catalog.css import require_preview_css
from pdpd.db.models.catalog import CssTemplate, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.versions import PdpVersion
from pdpd.db.version_store import content_hash, maybe_spill
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores import context as context_service
from pdpd.stores import versions as version_queries

__all__ = [
    "UNDO_DEPTH",
    "DRAFT_CAP",
    "NoLoadableVersionError",
    "DraftCapReached",
    "DraftNotFoundError",
    "LoadedCss",
    "LoadedSession",
    "TurnApplied",
    "UndoOutcome",
    "DraftSaved",
    "DraftSummary",
    "load_pdp",
    "loadable_version",
    "current_wip",
    "overwrite_wip",
    "apply_turn",
    "undo",
    "save_as_draft",
    "list_drafts",
    "discard_draft",
]

# Server-side undo depth — "last N turns" (accepted assumption, spec 02 §3). The client mirrors a
# deeper history; this is the durable floor.
UNDO_DEPTH = 20

# Draft economics: up to 10 draft PDPs per PDP; an 11th prompts a discard (spec 01 §4.3).
DRAFT_CAP = 10

# The one load-bearing field the editing agent rewrites; the WIP body lives here.
_BODY_FIELD = "description"


class NoLoadableVersionError(Exception):
    """The PDP has no pristine/live version to load (nothing has been captured for it yet)."""


class DraftNotFoundError(Exception):
    """The referenced draft does not exist as a draft version of this PDP in this store."""


@dataclass(frozen=True)
class DraftSummary:
    """One draft PDP, for the cap's discard prompt and draft management (spec 01 §4.3)."""

    version_id: uuid.UUID
    content_hash: str
    created_at: dt.datetime


class DraftCapReached(Exception):
    """Saving would exceed the 10-draft cap; the caller must prompt a discard (spec 01 §4.3).

    Carries the discard prompt's shape: the current drafts oldest-first and the **oldest** as the
    one-click default discard candidate.
    """

    def __init__(self, drafts: list[DraftSummary]) -> None:
        self.drafts = drafts
        self.cap = DRAFT_CAP
        # Oldest is the one-click default (spec 01 §4.3).
        self.default_discard_version_id = drafts[0].version_id if drafts else None
        super().__init__(
            f"this PDP already has {len(drafts)} draft PDPs (the cap is {DRAFT_CAP}); "
            "discard one to save another"
        )


@dataclass(frozen=True)
class LoadedCss:
    """The session's one loaded stylesheet (spec 01 §4: exactly one CSS per session)."""

    template_id: uuid.UUID
    source: str
    variant_signature: str
    content: str
    defined_classes: tuple[str, ...]


@dataclass(frozen=True)
class LoadedSession:
    """Everything the load-PDP endpoint returns for one editing session."""

    pdp_id: uuid.UUID
    wip_id: uuid.UUID
    loaded_version_id: uuid.UUID
    version_kind: str
    body: str
    fields: dict
    css: LoadedCss
    admin_context: str | None
    user_context: str | None
    user_context_reminder: bool
    turn_count: int
    undo_available: bool
    expires_at: dt.datetime
    # Greyed-out pdpd-added media the merchant deleted (spec 01 §5). No media is publishable in
    # this sandbox milestone, so this is an empty placeholder the frontend contract can rely on;
    # media reconciliation lands with the media unit.
    greyed_media: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class TurnApplied:
    """The result of :func:`apply_turn` — the turn's outcome plus the resulting WIP state."""

    result: TurnResult
    body: str
    turn_count: int
    undo_available: bool


@dataclass(frozen=True)
class DraftSaved:
    """The result of :func:`save_as_draft` — the new draft version plus the WIP's turn count."""

    version: PdpVersion
    turn_count: int


@dataclass(frozen=True)
class UndoOutcome:
    """The result of :func:`undo` — whether a turn was undone and the resulting body."""

    undone: bool
    body: str
    turn_count: int
    undo_available: bool
    message: str | None = None


# --- version reading -------------------------------------------------------------------------
def read_version_fields(version: PdpVersion, blobs: BlobStore) -> dict:
    """Reconstruct a version's logical field payloads, inlining a spilled body from the blobs.

    Delegates to the version store's one rehydration path so the editor, the diff, and the
    Version Manager can never disagree about what a spilled version contains (issue #55).
    """
    return version_queries.rehydrate_fields(version, blobs)


def _live_version(db: DbSession, pdp_id: uuid.UUID) -> PdpVersion | None:
    """The pristine/live version to load: the currently-live one, else the newest baseline.

    Drafts are never loaded as the pristine base — the base is the pristine/live PDP (spec 02 §3).
    """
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


def loadable_version(db: DbSession, pdp_id: uuid.UUID, *, store_id: uuid.UUID) -> PdpVersion | None:
    """The pristine/live version an editing session loads, **scoped to the owning store**.

    Public because the watch path (issue #98) drafts from **exactly** the base the editor would
    load, and two implementations of "which version is the page right now" would be two chances to
    disagree.

    ``store_id`` is required and is not decorative: store is the tenant boundary, and this is the
    one version read a *background* caller reaches without an HTTP route's PDP-ownership guard in
    front of it. A ``pdp_id`` belonging to another store reads as "no loadable version", never as
    that store's body.
    """
    owner = db.scalar(select(Pdp.store_id).where(Pdp.id == pdp_id))
    if owner is None or owner != store_id:
        return None
    return _live_version(db, pdp_id)


def _session_css(db: DbSession, store_id: uuid.UUID, blobs: BlobStore) -> LoadedCss:
    """The session's one loaded stylesheet. Raises :class:`PreviewBlockedError` without one.

    Precise per-PDP template matching (target vs loaded consistency) is a bulk concern (spec 01
    §12.6); the editor loads the store's current stylesheet — the most recent variant.
    """
    require_preview_css(db, store_id)  # PreviewBlocked without a stylesheet (spec 01 §4)
    template = db.scalar(
        select(CssTemplate)
        .where(CssTemplate.store_id == store_id)
        .order_by(CssTemplate.fetched_at.desc())
        .limit(1)
    )
    content = blobs.get(template.content_hash).decode("utf-8")
    return LoadedCss(
        template_id=template.id,
        source=template.source,
        variant_signature=template.variant_signature,
        content=content,
        defined_classes=tuple(sorted(extract_defined_classes(content))),
    )


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _abandon_horizon() -> dt.datetime:
    return _now() + dt.timedelta(days=3)


# --- load ------------------------------------------------------------------------------------
def load_pdp(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    blobs: BlobStore,
) -> LoadedSession:
    """Load a PDP into an editing session: version + one CSS + both contexts + greyed media.

    Creates the session's WIP from the pristine/live body on first load, or resumes the existing
    one. Raises :class:`PreviewBlockedError` if the store has no stylesheet (the editor will not
    render a preview without one) and :class:`NoLoadableVersionError` if the PDP has no
    pristine/live version to load in **this** store.

    The version read is **store-scoped** (:func:`loadable_version`, not the bare ``_live_version``):
    store is the tenant boundary, so a ``pdp_id`` owned by another store reads as "no loadable
    version" — never that store's body — and no WIP row is created for it. The HTTP route's
    ``_require_pdp`` guard rejects the same PDP earlier; this is the data-layer half of that
    defense (issue #102), so a foreign UUID cannot reach another tenant's body even if a caller
    ever reached the service without the route guard.
    """
    css = _session_css(db, store_id, blobs)  # raises PreviewBlockedError without a stylesheet

    version = loadable_version(db, pdp_id, store_id=store_id)
    if version is None:
        raise NoLoadableVersionError(
            "this PDP has no pristine or live version to load into the editor yet"
        )
    base_fields = read_version_fields(version, blobs)

    wip = db.scalar(
        select(WipState).where(
            WipState.store_id == store_id,
            WipState.pdp_id == pdp_id,
            WipState.user_id == user_id,
        )
    )
    if wip is None:
        wip = WipState(
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=user_id,
            current_fields=base_fields,
            undo_stack=[],
            loaded_version_id=version.id,
            loaded_css_template_id=css.template_id,
            turn_count=0,
            updated_at=_now(),
            expires_at=_abandon_horizon(),
        )
        db.add(wip)
        db.flush()
    else:
        # Re-load resumes the session but re-pins the loaded stylesheet (one CSS per session).
        wip.loaded_css_template_id = css.template_id
        wip.expires_at = _abandon_horizon()
        db.flush()

    admin_row = context_service.get_store_context(db, store_id)
    user_row = context_service.get_user_context(db, store_id, user_id)

    return LoadedSession(
        pdp_id=pdp_id,
        wip_id=wip.id,
        loaded_version_id=version.id,
        version_kind=version.kind,
        body=str(wip.current_fields.get(_BODY_FIELD, "")),
        fields=dict(wip.current_fields),
        css=css,
        admin_context=admin_row.text if admin_row is not None else None,
        user_context=user_row.text if user_row is not None else None,
        user_context_reminder=bool(user_row is not None and user_row.text.strip()),
        turn_count=wip.turn_count,
        undo_available=bool(wip.undo_stack),
        expires_at=wip.expires_at,
    )


def _load_wip(db: DbSession, store_id, pdp_id, user_id) -> WipState | None:
    return db.scalar(
        select(WipState).where(
            WipState.store_id == store_id,
            WipState.pdp_id == pdp_id,
            WipState.user_id == user_id,
        )
    )


def current_wip(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, user_id: uuid.UUID
) -> WipState | None:
    """This user's WIP for a PDP, or ``None`` (public alias of the session lookup).

    Public so a non-model edit that still belongs in the session — the surgical supersession of
    issue #98 — reads the same row a turn does, rather than re-deriving "the current WIP".
    """
    return _load_wip(db, store_id, pdp_id, user_id)


def overwrite_wip(db: DbSession, *, wip: WipState, new_body: str, prompt: str) -> WipState:
    """Overwrite the WIP body, pushing the prior fields onto the undo stack (capped at N).

    The one place a WIP body changes. :func:`apply_turn` calls it after a successful model turn and
    the supersession path calls it after a successful surgical edit, so **both** land on the undo
    stack identically — an edit that could not be undone would be a different product.
    """
    prior_fields = dict(wip.current_fields)
    stack = list(wip.undo_stack)
    stack.append({"fields": prior_fields, "prompt": prompt, "at": _now().isoformat()})
    wip.undo_stack = stack[-UNDO_DEPTH:]
    wip.current_fields = {**prior_fields, _BODY_FIELD: new_body}
    wip.turn_count = wip.turn_count + 1
    wip.updated_at = _now()
    wip.expires_at = _abandon_horizon()
    db.flush()
    return wip


# --- a turn (overwrite + undo) ---------------------------------------------------------------
def apply_turn(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    prompt: str,
    gateway: ModelGateway,
    blobs: BlobStore,
    edit_strategy: turn_engine.EditStrategy = turn_engine.default_stub_edit_strategy,
) -> TurnApplied:
    """Run one NL turn against the session's WIP.

    On :data:`~pdpd.ai.editing.APPLIED`, overwrites the WIP body and pushes the prior body onto
    the undo stack (capped at :data:`UNDO_DEPTH`). On **any** failure — model error, a lost/dup
    mask token, an emission violation — the WIP is left **exactly** as it was and the turn's
    failure is returned for the caller to report plainly.
    """
    wip = _load_wip(db, store_id, pdp_id, user_id)
    if wip is None:
        raise NoLoadableVersionError("no editing session is loaded for this PDP")

    css = _session_css(db, store_id, blobs)
    defined_classes = set(css.defined_classes)
    assembled = assemble_session_prompt(db, store_id=store_id, user_id=user_id, turn_prompt=prompt)

    body = str(wip.current_fields.get(_BODY_FIELD, ""))
    result = turn_engine.run_turn(
        body=body,
        assembled=assembled,
        gateway=gateway,
        defined_classes=defined_classes,
        edit_strategy=edit_strategy,
    )

    if not result.applied:
        # WIP untouched — no write at all (the failure path must not mutate the row).
        return TurnApplied(
            result=result,
            body=body,
            turn_count=wip.turn_count,
            undo_available=bool(wip.undo_stack),
        )

    # Overwrite, pushing the prior body onto the undo stack (newest last, capped).
    overwrite_wip(db, wip=wip, new_body=str(result.new_body), prompt=prompt)

    return TurnApplied(
        result=result,
        body=str(result.new_body),
        turn_count=wip.turn_count,
        undo_available=bool(wip.undo_stack),
    )


def undo(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, user_id: uuid.UUID
) -> UndoOutcome:
    """Undo the last turn. An empty stack **says so** rather than erroring (spec 01 §4)."""
    wip = _load_wip(db, store_id, pdp_id, user_id)
    if wip is None:
        raise NoLoadableVersionError("no editing session is loaded for this PDP")

    stack = list(wip.undo_stack)
    if not stack:
        return UndoOutcome(
            undone=False,
            body=str(wip.current_fields.get(_BODY_FIELD, "")),
            turn_count=wip.turn_count,
            undo_available=False,
            message="nothing to undo",
        )

    entry = stack.pop()
    wip.undo_stack = stack
    wip.current_fields = dict(entry["fields"])
    wip.turn_count = max(0, wip.turn_count - 1)
    wip.updated_at = _now()
    wip.expires_at = _abandon_horizon()
    db.flush()

    return UndoOutcome(
        undone=True,
        body=str(wip.current_fields.get(_BODY_FIELD, "")),
        turn_count=wip.turn_count,
        undo_available=bool(stack),
    )


# --- save as draft ---------------------------------------------------------------------------
def list_drafts(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> list[DraftSummary]:
    """This PDP's current draft PDPs, **oldest first** (the discard prompt's ordering)."""
    rows = db.scalars(
        select(PdpVersion)
        .where(
            PdpVersion.store_id == store_id,
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind == "draft",
        )
        .order_by(PdpVersion.created_at.asc(), PdpVersion.id.asc())
    )
    return [
        DraftSummary(version_id=r.id, content_hash=r.content_hash, created_at=r.created_at)
        for r in rows
    ]


def discard_draft(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, version_id: uuid.UUID
) -> None:
    """Discard (delete) a draft PDP. Its draft media cascades away with it (spec 01 §5).

    Only a ``kind=draft`` version of this PDP is deletable (the DB triggers already forbid
    deleting a ``baseline``/``published`` row); a discarded draft is unrecoverable.
    """
    draft = db.get(PdpVersion, version_id)
    if (
        draft is None
        or draft.store_id != store_id
        or draft.pdp_id != pdp_id
        or draft.kind != "draft"
    ):
        raise DraftNotFoundError(f"no draft {version_id} on this PDP")
    db.delete(draft)  # ON DELETE CASCADE removes the draft's media (spec 01 §5)
    db.flush()


def save_as_draft(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    blobs: BlobStore,
    discard_version_id: uuid.UUID | None = None,
) -> DraftSaved:
    """Fork the current WIP into a ``pdp_version`` (``kind=draft``) — keeping a direction.

    The WIP itself never enters version history; this is the explicit fork (spec 01 §4.2). The
    draft's content is content-addressed and its body spills to the blob seam over the threshold,
    exactly like any version.

    **The 10-draft cap (spec 01 §4.3):** at the cap, the save is refused with
    :class:`DraftCapReached` (carrying the discard prompt) unless ``discard_version_id`` names a
    draft to discard first — the oldest being the one-click default the caller offers.
    """
    wip = _load_wip(db, store_id, pdp_id, user_id)
    if wip is None:
        raise NoLoadableVersionError("no editing session is loaded for this PDP")

    if discard_version_id is not None:
        discard_draft(db, store_id=store_id, pdp_id=pdp_id, version_id=discard_version_id)

    drafts = list_drafts(db, store_id=store_id, pdp_id=pdp_id)
    if len(drafts) >= DRAFT_CAP:
        raise DraftCapReached(drafts)

    logical_fields = dict(wip.current_fields)
    digest = content_hash(logical_fields)

    body = str(logical_fields.get(_BODY_FIELD, ""))
    inline_body, body_blob_ref = maybe_spill(body.encode("utf-8"), blobs)
    stored_fields = dict(logical_fields)
    if body_blob_ref is not None:  # spilled to a blob — the row keeps only the pointer
        stored_fields.pop(_BODY_FIELD, None)

    draft = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=digest,
        fields=stored_fields,
        body_blob_ref=body_blob_ref,
        kind="draft",
        # The draft's content is pdpd-authored (the editing agent), as distinct from a
        # free-tier verified paste; kind=draft is what marks it un-published.
        provenance="pdpd_push",
        created_by=user_id,
    )
    db.add(draft)
    db.flush()
    return DraftSaved(version=draft, turn_count=wip.turn_count)
