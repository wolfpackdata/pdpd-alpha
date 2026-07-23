"""The platform-neutral dynamic group rule pdpd owns (ADR 0003 decision 1, issue #99).

Spec 01 §16.6. A merchant binds a source to a *group* of products with a predicate — brand/vendor,
tag, title/URL contains, product type, or identifier — and pdpd re-evaluates that predicate against
**the platform's own filter API** rather than leaning on any native grouping (only Shopify has a
server-side dynamic set; two of three platforms don't). pdpd stores the *rule*; the adapter's
per-platform resolver (:meth:`pdpd.adapters.interface.PlatformAdapter.resolve_rule`) turns one
predicate into a platform query and returns matching normalized ids.

**Membership is a query, not a snapshot.** :func:`resolve_group_membership` re-resolves the rule
every time it runs, so a **newly-added matching product auto-inherits** the source: the resolver
sees it because the platform's filter now returns it, and pdpd links the source to its PDP. That is
ADR 0003's "future matching products auto-inherit" — kept true by re-query, and kept *fresh* by the
webhook seam (:func:`refresh_store_rules`), which a catalog-change event fires.

**Auto-inherit reuses the link service.** A matched product's PDP gets the source attached through
:func:`pdpd.sources.watch.link_source_to_pdp`, so the ADR-0004 cap of 1–2 sources per PDP and the
store-tenancy checks are the *same* ones the manual attach path enforces — a group rule can never
put a third source on a page, and never links across a store boundary.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import PredicateKind, RulePredicate
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.group_rules import SourceGroupRule
from pdpd.db.models.sources import ExternalSource
from pdpd.sources import watch as watch_service

__all__ = [
    "PREDICATE_KINDS",
    "GroupRuleReason",
    "GroupRuleError",
    "MembershipOutcome",
    "MembershipResult",
    "create_group_rule",
    "get_group_rule",
    "list_group_rules",
    "delete_group_rule",
    "resolve_group_membership",
    "refresh_store_rules",
]

#: The predicate kinds a group rule accepts — the exact set of the platform-neutral predicate the
#: adapter resolves. Named off :class:`PredicateKind` so the router, the DB enum and the resolver
#: can never drift into three different ideas of what a predicate kind is.
PREDICATE_KINDS: frozenset[str] = frozenset(k.value for k in PredicateKind)


class GroupRuleReason(StrEnum):
    """Machine-readable refusal codes for the group-rule surface (D-023) — never merchant copy."""

    SOURCE_NOT_FOUND = "source_not_found"
    RULE_NOT_FOUND = "rule_not_found"
    UNKNOWN_PREDICATE_KIND = "unknown_predicate_kind"
    EMPTY_PREDICATE_VALUE = "empty_predicate_value"


class GroupRuleError(Exception):
    """A group-rule operation was refused for a machine-stateable reason (carries a code)."""

    def __init__(self, reason: GroupRuleReason, *, detail: str | None = None) -> None:
        super().__init__(detail or reason.value)
        self.reason = reason
        self.detail = detail


class MembershipOutcome(StrEnum):
    """What became of one matched product during a re-resolution."""

    LINKED = "linked"  # the source was newly attached to this product's PDP (auto-inherit)
    ALREADY_LINKED = "already_linked"  # the source was already attached — a no-op
    NO_PDP = "no_pdp"  # the platform matched a product pdpd has no PDP row for (not yet indexed)
    CAP_REACHED = "cap_reached"  # the PDP already carries the ADR-0004 limit of sources


@dataclass(frozen=True)
class MembershipEntry:
    """One matched product's membership outcome — ids and a code only (D-023)."""

    platform_product_id: str
    outcome: MembershipOutcome
    pdp_id: uuid.UUID | None = None


@dataclass
class MembershipResult:
    """What a re-resolution of one rule did: the matched ids and each one's outcome."""

    rule_id: uuid.UUID
    source_id: uuid.UUID
    matched_product_ids: tuple[str, ...]
    entries: list[MembershipEntry] = field(default_factory=list)

    @property
    def linked_pdp_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(e.pdp_id for e in self.entries if e.outcome is MembershipOutcome.LINKED)

    @property
    def member_pdp_ids(self) -> tuple[uuid.UUID, ...]:
        """Every PDP the source now speaks for through this rule (linked this pass or already)."""
        return tuple(
            e.pdp_id
            for e in self.entries
            if e.pdp_id is not None
            and e.outcome in (MembershipOutcome.LINKED, MembershipOutcome.ALREADY_LINKED)
        )


def _source_or_raise(db: DbSession, store_id: uuid.UUID, source_id: uuid.UUID) -> ExternalSource:
    row = db.scalar(
        select(ExternalSource).where(
            ExternalSource.id == source_id, ExternalSource.store_id == store_id
        )
    )
    if row is None:
        raise GroupRuleError(GroupRuleReason.SOURCE_NOT_FOUND, detail=str(source_id))
    return row


def create_group_rule(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    user_id: uuid.UUID,
    predicate_kind: str,
    predicate_value: str,
) -> SourceGroupRule:
    """Create (or re-place) the group rule on a source — one rule per source.

    Validates the predicate against the owned set and refuses an empty value with a machine code
    (an empty ``brand`` would resolve to *every* product with no brand, which is not a group a
    merchant meant to define). Re-creating a rule on the same source re-places its predicate.
    """
    _source_or_raise(db, store_id, source_id)
    kind = (predicate_kind or "").strip().lower()
    if kind not in PREDICATE_KINDS:
        raise GroupRuleError(GroupRuleReason.UNKNOWN_PREDICATE_KIND, detail=predicate_kind)
    value = (predicate_value or "").strip()
    if not value:
        raise GroupRuleError(GroupRuleReason.EMPTY_PREDICATE_VALUE, detail=predicate_value)

    row = db.scalar(
        select(SourceGroupRule).where(
            SourceGroupRule.store_id == store_id, SourceGroupRule.source_id == source_id
        )
    )
    if row is None:
        row = SourceGroupRule(
            store_id=store_id,
            source_id=source_id,
            predicate_kind=kind,
            predicate_value=value,
            enabled=True,
            created_by=user_id,
        )
        db.add(row)
    else:
        row.predicate_kind = kind
        row.predicate_value = value
        row.enabled = True
        row.last_resolved_at = None
    db.flush()
    return row


def get_group_rule(db: DbSession, *, store_id: uuid.UUID, rule_id: uuid.UUID) -> SourceGroupRule:
    """One rule of this store, or :class:`GroupRuleError`."""
    row = db.scalar(
        select(SourceGroupRule).where(
            SourceGroupRule.id == rule_id, SourceGroupRule.store_id == store_id
        )
    )
    if row is None:
        raise GroupRuleError(GroupRuleReason.RULE_NOT_FOUND, detail=str(rule_id))
    return row


def list_group_rules(db: DbSession, *, store_id: uuid.UUID) -> tuple[SourceGroupRule, ...]:
    """This store's group rules, in creation order."""
    return tuple(
        db.scalars(
            select(SourceGroupRule)
            .where(SourceGroupRule.store_id == store_id)
            .order_by(SourceGroupRule.created_at, SourceGroupRule.id)
        ).all()
    )


def delete_group_rule(db: DbSession, *, store_id: uuid.UUID, rule_id: uuid.UUID) -> None:
    """Remove a group rule. Existing source↔PDP links survive it — unlinking is its own act."""
    row = get_group_rule(db, store_id=store_id, rule_id=rule_id)
    db.delete(row)
    db.flush()


def resolve_group_membership(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    rule: SourceGroupRule,
    adapter: PlatformAdapter,
    now: dt.datetime | None = None,
) -> MembershipResult:
    """Re-evaluate one rule against the platform filter API and auto-inherit new members.

    The predicate is handed to the adapter's platform resolver
    (:meth:`~pdpd.adapters.interface.PlatformAdapter.resolve_rule`); the matched platform ids are
    mapped to this store's PDP rows, and the source is attached to each — newly for a product the
    catalog just grew to include, idempotently for one already linked. A matched product pdpd has no
    PDP row for is reported (``NO_PDP``), not linked to nothing; a PDP already at the source cap is
    reported (``CAP_REACHED``), never given a third source.
    """
    predicate = RulePredicate(kind=PredicateKind(rule.predicate_kind), value=rule.predicate_value)
    resolution = adapter.resolve_rule(predicate)
    matched_ids = tuple(resolution.matched_product_ids)

    # Map platform ids → this store's PDP rows in one query (store-scoped; a page of another store
    # is invisible here, so a rule can never reach across the tenant boundary).
    pdps = db.scalars(
        select(Pdp).where(
            Pdp.store_id == store_id, Pdp.platform_product_id.in_(matched_ids or ("",))
        )
    ).all()
    pdp_by_pid = {p.platform_product_id: p for p in pdps}

    entries: list[MembershipEntry] = []
    for pid in matched_ids:
        pdp = pdp_by_pid.get(pid)
        if pdp is None:
            entries.append(
                MembershipEntry(platform_product_id=pid, outcome=MembershipOutcome.NO_PDP)
            )
            continue
        already = pdp.id in set(
            watch_service.linked_pdp_ids(db, store_id=store_id, source_id=rule.source_id)
        )
        if already:
            entries.append(
                MembershipEntry(
                    platform_product_id=pid,
                    outcome=MembershipOutcome.ALREADY_LINKED,
                    pdp_id=pdp.id,
                )
            )
            continue
        try:
            watch_service.link_source_to_pdp(
                db,
                store_id=store_id,
                source_id=rule.source_id,
                pdp_id=pdp.id,
                user_id=rule.created_by,
            )
        except watch_service.WatchError as exc:
            if exc.reason is watch_service.WatchReason.TOO_MANY_SOURCES:
                entries.append(
                    MembershipEntry(
                        platform_product_id=pid,
                        outcome=MembershipOutcome.CAP_REACHED,
                        pdp_id=pdp.id,
                    )
                )
                continue
            raise
        entries.append(
            MembershipEntry(
                platform_product_id=pid, outcome=MembershipOutcome.LINKED, pdp_id=pdp.id
            )
        )

    rule.last_resolved_at = now or dt.datetime.now(dt.UTC)
    db.flush()
    return MembershipResult(
        rule_id=rule.id,
        source_id=rule.source_id,
        matched_product_ids=matched_ids,
        entries=entries,
    )


def refresh_store_rules(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    adapter: PlatformAdapter,
    now: dt.datetime | None = None,
) -> tuple[MembershipResult, ...]:
    """Re-resolve **every enabled** group rule of a store — the webhook-kept-fresh seam.

    A catalog-change webhook (``product.create`` / ``product.update``) fires this: each rule is
    re-evaluated against the platform filter API, so a product the change made newly-matching
    auto-inherits its rule's source. Re-resolution is idempotent for products already linked, so
    firing it on every webhook is safe (the mock drives the membership change in a test).
    """
    results: list[MembershipResult] = []
    for rule in list_group_rules(db, store_id=store_id):
        if not rule.enabled:
            continue
        results.append(
            resolve_group_membership(db, store_id=store_id, rule=rule, adapter=adapter, now=now)
        )
    return tuple(results)
