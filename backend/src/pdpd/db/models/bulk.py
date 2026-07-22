"""Bulk-action models (spec 03 §4) — the saved setup, the run, its buckets, its per-page record.

Four spec tables plus one enforcement table. The properties spec 01 §12 and spec 03 §4 assert as
*structural* are enforced by the database here, not by application care:

* **There is always exactly one ``autosave`` row per store/user** — a partial unique index on
  ``(store_id, created_by) WHERE status = 'autosave'``. The setup auto-saves as it is built
  (spec 01 §12.2); a second autosave for the same user cannot exist.
* **The exemplar is a reference, never a copy** — ``exemplar_version_id`` is a foreign key to
  ``pdp_version``. There is no column anywhere in this module that could hold version *content*,
  so a saved bulk action cannot drift from the version it points at.
* **The evidence gate is hard** — a ``CHECK`` constraint on ``bulk_run`` makes any state other
  than ``pending_evidence`` require all three of exemplar version, approving user, and verified-at
  timestamp. No route, worker, or raw ``UPDATE`` can move a run toward fan-out without evidence;
  the application gate in :mod:`pdpd.stores.bulk_evidence` is the *first* line, this is the last.
* **Buckets are disjoint and non-empty by construction** — ``bulk_bucket.size > 0`` is a CHECK,
  and ``bulk_bucket_member`` carries a unique ``(bulk_run_id, pdp_id)``, so one page can belong to
  exactly one bucket of a run. ``bulk_bucket_member`` is the one table beyond spec 03 §4's three:
  the spec states disjointness as a property but gives no column that could hold it, and a claim
  that expensive is worth a constraint rather than a convention.
* **A page is metered once** — ``bulk_page_outcome`` carries a unique ``(bulk_run_id, pdp_id)``:
  the per-page idempotency anchor a resumed run consults before touching a page. Only
  ``published`` rows meter (spec 01 §12.7); the fan-out and its metering are the next unit's work,
  but the anchor they need lands with the schema so it can never be retrofitted around.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: A saved bulk action is *the* always-present autosave, a user-named save (spec 03 §4), or the
#: frozen ``run_snapshot`` a run is opened against. The third is not a thing the user saves: opening
#: a run off the autosave copies it, because the autosave is upserted on every keystroke of the
#: setup and a run's inputs are part of the record.
SAVED_BULK_ACTION_STATUS = sa.Enum(
    "autosave", "named", "run_snapshot", name="saved_bulk_action_status"
)

#: The target-selection kinds of spec 01 §12.1.
SELECTION_RULE_KIND = sa.Enum(
    "catalog", "collection", "url_pattern", "title_pattern", name="selection_rule_kind"
)

#: The run states of spec 03 §4, named once here so the services that gate on them and the schema
#: that stores them cannot drift apart. ``pending_evidence`` is the only state reachable without
#: evidence — the CHECK constraint below makes that structural.
PENDING_EVIDENCE = "pending_evidence"
APPROVED = "approved"
RUNNING = "running"
PAUSED_BETWEEN_BUCKETS = "paused_between_buckets"
STOPPED_AT_CAP = "stopped_at_cap"
DONE = "done"

BULK_RUN_STATE = sa.Enum(
    PENDING_EVIDENCE,
    APPROVED,
    RUNNING,
    PAUSED_BETWEEN_BUCKETS,
    STOPPED_AT_CAP,
    DONE,
    name="bulk_run_state",
)

#: Which natural break a bucket was derived from (spec 01 §12.5). ``size_fallback`` is the
#: announced no-usable-structure case — it is a value, not a silence.
BULK_BUCKET_DERIVATION = sa.Enum(
    "collection",
    "tag",
    "url",
    "product_type",
    "vendor",
    "template",
    "size_fallback",
    name="bulk_bucket_derivation",
)

BULK_BUCKET_STATE = sa.Enum(
    "pending", "running", "paused", "done", "skipped", name="bulk_bucket_state"
)

#: The per-page outcomes of spec 03 §4. Only ``published`` meters.
BULK_PAGE_OUTCOME = sa.Enum(
    "published",
    "flagged_skipped",
    "css_mismatch",
    "judge_failed",
    "error",
    name="bulk_page_outcome_kind",
)


class SavedBulkAction(Base):
    """A saved bulk setup — *an intention, never a work order* (spec 03 §4, spec 01 §12.2).

    ``selection_rule`` is the thing that survives; ``resolved_snapshot`` is only what the rule
    matched **at save time**, kept so the run can show the user what changed. The rule is
    re-resolved at run time (:func:`pdpd.stores.bulk_setup.resolve_at_run_time`) — a saved action
    that fanned out over its snapshot would be publishing to a catalog that no longer exists.
    """

    __tablename__ = "saved_bulk_action"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    label: Mapped[str | None] = mapped_column(sa.String(255))
    status: Mapped[str] = mapped_column(SAVED_BULK_ACTION_STATUS, nullable=False)

    #: The evidence exemplar — **a reference, never a copy** (spec 03 §4).
    exemplar_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))

    selection_rule_kind: Mapped[str] = mapped_column(SELECTION_RULE_KIND, nullable=False)
    #: {"value": ...} — the kind's parameters. ``catalog`` carries none.
    selection_rule_params: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )

    #: {"pdp_ids": [...], "size": N, "resolved_at": iso} — what the rule matched at save time.
    resolved_snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    #: The forecast at save time. Null until a forecast has actually been computed — pdpd never
    #: shows a cost it did not measure, and 0 is a measurement, not a placeholder.
    cost_estimate_at_save: Mapped[dict | None] = mapped_column(JSONB)

    saved_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # Exactly one autosave per store/user — the "there is always a *last* bulk action setup"
        # of spec 01 §12.2, enforced rather than assumed.
        sa.Index(
            "uq_saved_bulk_action_one_autosave",
            "store_id",
            "created_by",
            unique=True,
            postgresql_where=sa.text("status = 'autosave'"),
        ),
        sa.Index("ix_saved_bulk_action_store_status", "store_id", "status", "saved_at"),
        # A named save is named. The autosave is not required to be.
        sa.CheckConstraint(
            "status <> 'named' OR (label IS NOT NULL AND btrim(label) <> '')",
            name="ck_saved_bulk_action_named_has_label",
        ),
    )


class BulkRun(Base):
    """One bulk run — the ``bulk_run_id`` every touched version carries (spec 03 §4).

    The evidence triple (``exemplar_version_id`` + ``approved_by`` + ``verified_at``) is required
    by CHECK for every state except ``pending_evidence``: the gate of spec 01 §12.3 is a property
    of the schema, so "no path may fan out without it" holds for paths that do not exist yet.
    ``evidence_content_hash`` records *what was verified*, so "the evidence page has since
    changed" is a measured comparison rather than a guess.

    **The run owns its approved scope.** ``selection_rule_kind`` / ``selection_rule_params`` /
    ``approved_snapshot`` are a *copy*, taken when the run is opened, of the selection the human is
    signing off on. The run never reads scope back out of ``saved_bulk_action`` again, so editing a
    saved action — including the autosave, which the setup upserts as it is built — cannot move the
    scope of a run already open, and the added/removed diff the run reports is a diff against what
    was actually approved. The rule still **re-resolves** at run time (spec 01 §12.2: a saved bulk
    action is an intention, not a work order); what is frozen is the approval, not the catalog.
    """

    __tablename__ = "bulk_run"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    saved_bulk_action_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("saved_bulk_action.id"), nullable=False, index=True
    )
    state: Mapped[str] = mapped_column(BULK_RUN_STATE, nullable=False)

    # --- the approved scope, copied onto the run at creation -----------------------------------
    #: The selection rule **as approved for this run**. A copy, never a lookup.
    selection_rule_kind: Mapped[str] = mapped_column(SELECTION_RULE_KIND, nullable=False)
    selection_rule_params: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    #: {"pdp_ids": [...], "size": N, "resolved_at": iso} — the set the human approved. The
    #: run-time re-resolution is diffed against *this*, not against the saved action's snapshot.
    approved_snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    #: When, and by whom, that scope was last confirmed — set at creation and again whenever the
    #: user re-confirms a scope that has since drifted.
    scope_confirmed_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    scope_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))

    # --- the evidence triple (spec 01 §12.3) --------------------------------------------------
    exemplar_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))
    exemplar_pdp_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp.id"))
    #: The content hash that was live and hand-verified — the staleness comparison's left side.
    evidence_content_hash: Mapped[str | None] = mapped_column(sa.String(64))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    verified_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))

    #: Counts, filled by the fan-out (next unit). Absent means not yet measured.
    totals: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    #: The saved bulk action holding the pages a ``stopped_at_cap`` halt did not reach (spec 01
    #: §12.4/§12.7: *"the remainder returned as a saved bulk action"*). NULL on every run that was
    #: not halted by a cap — the remainder is a thing pdpd made, so its absence is the statement
    #: that no cap stopped this run.
    remainder_saved_action_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("saved_bulk_action.id")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # THE EVIDENCE GATE. Any state past pending_evidence requires the full triple.
        sa.CheckConstraint(
            "state = 'pending_evidence' OR ("
            "exemplar_version_id IS NOT NULL AND approved_by IS NOT NULL "
            "AND verified_at IS NOT NULL)",
            name="ck_bulk_run_evidence_gate",
        ),
        # A run always carries the page set it was approved against — an empty list is a
        # measurement (a rule that matched nothing), a missing list is a run with no record of
        # what anybody signed off on, and that is unrepresentable.
        sa.CheckConstraint(
            "jsonb_typeof(approved_snapshot -> 'pdp_ids') IS NOT DISTINCT FROM 'array'",
            name="ck_bulk_run_scope_recorded",
        ),
        sa.Index("ix_bulk_run_store_state", "store_id", "state", "created_at"),
    )


class BulkBucket(Base):
    """A pdpd-derived, user-ordered bucket of a run (spec 03 §4, spec 01 §12.5).

    pdpd defines the buckets; the user only orders them — which is why ``user_order`` is the only
    column a reorder touches. ``size`` is the measured member count, and the CHECK makes an empty
    bucket unrepresentable.
    """

    __tablename__ = "bulk_bucket"

    id: Mapped[uuid.UUID] = uuid_pk()
    bulk_run_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("bulk_run.id"), nullable=False, index=True
    )
    derivation: Mapped[str] = mapped_column(BULK_BUCKET_DERIVATION, nullable=False)
    #: The natural break's value (the tag, the brand, the URL segment); the tranche label under
    #: ``size_fallback``.
    derivation_value: Mapped[str] = mapped_column(sa.String(512), nullable=False)
    user_order: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    state: Mapped[str] = mapped_column(
        BULK_BUCKET_STATE, nullable=False, server_default=sa.text("'pending'")
    )
    size: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    #: Measured heterogeneity vs. the exemplar's template — the rising-uncertainty sort key. NULL
    #: when the exemplar's template is unknown: an unmeasurable number is absent, never zero.
    uncertainty: Mapped[float | None] = mapped_column(sa.Float)
    published_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="0")
    skipped_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="0")
    failed_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="0")
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("bulk_run_id", "user_order", name="uq_bulk_bucket_run_order"),
        sa.UniqueConstraint(
            "bulk_run_id", "derivation", "derivation_value", name="uq_bulk_bucket_run_value"
        ),
        # Non-empty by construction (spec 03 §4).
        sa.CheckConstraint("size > 0", name="ck_bulk_bucket_non_empty"),
    )


class BulkBucketMember(Base):
    """Which pages a bucket holds — the structural half of "disjoint by construction".

    Not one of spec 03 §4's three tables: the spec asserts disjointness as a property, and this is
    the constraint that makes it one. The unique ``(bulk_run_id, pdp_id)`` means a page cannot be
    planned into two buckets of the same run — the same shape as ``bulk_page_outcome``'s per-page
    anchor, one stage earlier.
    """

    __tablename__ = "bulk_bucket_member"

    id: Mapped[uuid.UUID] = uuid_pk()
    bulk_run_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("bulk_run.id"), nullable=False, index=True
    )
    bucket_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("bulk_bucket.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("bulk_run_id", "pdp_id", name="uq_bulk_bucket_member_run_pdp"),
    )


class BulkPageOutcome(Base):
    """What happened to one page in one run (spec 03 §4) — the per-page idempotency anchor.

    A resumed run consults this before touching a page, which is how worker death cannot produce a
    second publish (and therefore cannot produce a second credit event). Only ``published`` rows
    meter. The fan-out that writes these lands in the next unit; the anchor lands with the schema.
    """

    __tablename__ = "bulk_page_outcome"

    id: Mapped[uuid.UUID] = uuid_pk()
    bulk_run_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("bulk_run.id"), nullable=False, index=True
    )
    bucket_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("bulk_bucket.id"))
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(BULK_PAGE_OUTCOME, nullable=False)
    version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))
    #: Which judge tier this page actually reached — 1, or 2 when tier 2 was escalated to. NULL
    #: means the judge never ran on this page (it was skipped before it, or it failed earlier), and
    #: NULL is what keeps the run's escalation rate an honest fraction: the denominator is pages
    #: pdpd judged, not pages it walked. The D2 NFR ceiling (≥95% tier-1-only) is read off this
    #: column, so it is per-page measured data rather than a counter anybody could increment.
    judge_tier: Mapped[int | None] = mapped_column(sa.SmallInteger)
    sampled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    #: **Why** this page is in the confidence sample — the stratum that selected it (spec 01
    #: §12.8). NULL on every unsampled page. The sample is *presented*, so the reason it contains
    #: a page is a measured fact pdpd shows rather than a shuffle it asks to be trusted on.
    sample_stratum: Mapped[str | None] = mapped_column(sa.String(64))
    #: How far this page's published body moved from what was live before it — the *"largest
    #: diffs"* stratum's measurement (spec 01 §12.8), 0.0 (identical) to 1.0 (nothing in common),
    #: measured at publish time from the two bodies. NULL where pdpd did not publish the page and
    #: therefore has nothing to compare: an unmeasured diff is absent, never zero.
    diff_magnitude: Mapped[float | None] = mapped_column(sa.Float)
    detail: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One outcome per page per run — the anchor a resumed run reads before touching a page.
        sa.UniqueConstraint("bulk_run_id", "pdp_id", name="uq_bulk_page_outcome_run_pdp"),
        sa.Index("ix_bulk_page_outcome_run_outcome", "bulk_run_id", "outcome"),
    )
