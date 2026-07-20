"""Component: the free clipboard path end to end (spec 01 §8b; issue #44).

Over a real cluster + the mock Shopify adapter. The merchant's paste is simulated the way it
actually happens on free: **the test writes the field through the adapter directly**, standing in
for the merchant typing into their own admin — pdpd never writes on this path, and nothing here
lets it.

What these prove:

* the safety check is a **warning, not a gate** — a hard fail still hands over the clipboard;
* the package carries what the safety check protects, in the platform's format;
* only a **verified** paste commits a version, and it commits as ``provenance=verified_paste``
  with the predecessor closed and the diff filed;
* an unverified check commits **nothing** and says so honestly;
* the headless "we can't verify this page" case is never conflated with a failed paste.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.seams.model_gateway import StubModelGateway
from pdpd.stores import free_publish as free
from pdpd.stores import metrics_baseline as metrics_baseline_service
from pdpd.stores import tracked_sku as tracked_sku_service

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"

# A clean rewrite: prose only, nothing load-bearing, so tier 1 passes and tier 2 never fires.
CLEAN_BASELINE = (
    "<p>Nordic wool throw. Warm, heavy, and honest — woven from long-staple wool that holds its "
    "loft for years.</p>"
)
CLEAN_CANDIDATE = (
    "<p>Nordic wool throw — warm, heavy, honest. Long-staple wool, woven to hold its loft "
    "through a decade of winters.</p>"
)

# A rewrite that drops the review widget's script: a hard fail the free path must still allow.
HAZARD_BASELINE = (
    '<script src="https://cdn.judge.me/widget.js"></script>'
    '<div class="jdgm-widget"></div>'
    "<p>Nordic wool throw. Warm, heavy, honest.</p>"
)
HAZARD_CANDIDATE = (
    "<p>Nordic wool throw — warm, heavy, and honest about it, woven from long-staple wool.</p>"
)


@dataclass(frozen=True)
class Fixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    pdp_id: uuid.UUID
    url: str


class CountingGateway:
    """The stub gateway, wrapped so a test can assert how many model calls a flow actually made."""

    def __init__(self) -> None:
        self._inner = StubModelGateway()
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None):
        self.calls += 1
        return self._inner.complete(prompt, system=system)


def _seed(engine, *, baseline: str, candidate: str, mapped: bool = True) -> Fixture:
    """Seed a store + PDP + description mapping + baseline version + the merchant's WIP option."""
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    probe = MockShopifyAdapter()
    product = probe.read_product(_GID)

    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=seeded.store_id,
            platform_product_id=_GID,
            url=product.identifiers.url,
            title=product.identifiers.title,
        )
        db.add(pdp)
        db.flush()
        if mapped:
            db.add(
                FieldMapping(
                    store_id=seeded.store_id,
                    pdp_field="description",
                    platform_address="descriptionHtml",
                    mapped_by=seeded.user_id,
                )
            )
        db.add(
            PdpVersion(
                store_id=seeded.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": baseline}),
                fields={"description": baseline},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=seeded.store_id,
                pdp_id=pdp.id,
                user_id=seeded.user_id,
                current_fields={"description": candidate},
                undo_stack=[],
            )
        )
        db.commit()
        return Fixture(
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            pdp_id=pdp.id,
            url=product.identifiers.url,
        )


def _paste(adapter, body: str) -> None:
    """Stand in for the merchant pasting into their own admin and hitting Save.

    Deliberately the adapter's own write, called by the *test* — pdpd's free path never writes.
    """
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=body
            ),
        ),
    )


def _prepare(instance, fx: Fixture, gateway=None):
    with build_sessionmaker(instance.engine)() as db:
        prep = free.prepare_clipboard(
            db,
            store_id=fx.store_id,
            pdp_id=fx.pdp_id,
            user_id=fx.user_id,
            blobs=instance.seams.blobs,
            gateway=gateway or StubModelGateway(),
        )
        db.commit()
        return prep


def _check(instance, fx: Fixture, adapter, gateway=None):
    with build_sessionmaker(instance.engine)() as db:
        result = free.verify_paste(
            db,
            store_id=fx.store_id,
            pdp_id=fx.pdp_id,
            user_id=fx.user_id,
            adapter=adapter,
            blobs=instance.seams.blobs,
            gateway=gateway or StubModelGateway(),
        )
        db.commit()
        return result


# --- the hand-off ------------------------------------------------------------------------------
def test_clipboard_hands_over_the_platform_format_with_instructions(migrated_instance):
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    prep = _prepare(migrated_instance, fx)

    assert prep.package.format == "html_source"
    assert prep.package.content == CLEAN_CANDIDATE
    assert prep.package.lossless is True
    assert "Shopify admin" in " ".join(prep.package.instructions)
    assert prep.headline.startswith("Description copied to clipboard")
    assert prep.keep_working_label == "Keep working on this option"
    assert prep.check_label == "I pasted and launched, now check"


def test_safety_check_is_a_warning_not_a_gate_on_free(migrated_instance):
    """A hard fail still hands over the clipboard — pdpd can't refuse a publish it isn't doing."""
    fx = _seed(migrated_instance.engine, baseline=HAZARD_BASELINE, candidate=HAZARD_CANDIDATE)
    prep = _prepare(migrated_instance, fx)

    assert prep.verdict.blocks_publish is True  # tier 1 really did hard-fail this rewrite
    assert prep.report.outcome == "hard_fail"
    assert prep.blocks is False  # ...and the free path hands the package over regardless
    assert prep.package.content == HAZARD_CANDIDATE
    # The merchant is told the business consequence, not the taxonomy.
    consequences = " ".join(g.consequence for g in prep.report.groups)
    assert "script" in consequences.lower()


def test_clipboard_requires_the_mapping_precondition(migrated_instance):
    fx = _seed(
        migrated_instance.engine,
        baseline=CLEAN_BASELINE,
        candidate=CLEAN_CANDIDATE,
        mapped=False,
    )
    with build_sessionmaker(migrated_instance.engine)() as db:
        with pytest.raises(free.NothingToCopyError):
            free.prepare_clipboard(
                db,
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                user_id=fx.user_id,
                blobs=migrated_instance.seams.blobs,
                gateway=StubModelGateway(),
            )


# --- "I pasted and launched, now check" ---------------------------------------------------------
def test_verified_paste_commits_the_only_free_version_that_reaches_history(migrated_instance):
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, CLEAN_CANDIDATE)  # the merchant does it themselves

    result = _check(migrated_instance, fx, adapter)
    assert result.status == free.VERIFIED, result.message
    assert result.version is not None

    with build_sessionmaker(migrated_instance.engine)() as db:
        versions = list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == fx.pdp_id)
                .order_by(PdpVersion.live_from.asc())
            )
        )
        assert [v.kind for v in versions] == ["baseline", "published"]
        published = versions[-1]
        assert published.provenance == "verified_paste"  # not pdpd_push — pdpd didn't push
        assert published.live_until is None
        assert versions[0].live_until is not None  # the predecessor was closed
        assert published.diff_ref is not None
        assert published.judge_report_ref is not None

        # Metrics tracking starts: the publish meter event committed with the version.
        meters = list(
            db.scalars(
                select(UsageEvent).where(
                    UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
                )
            )
        )
        assert [m.operation for m in meters] == ["free_verified_paste"]


def test_a_bad_paste_fails_honestly_and_commits_nothing(migrated_instance):
    """Never checked or check fails → it stays a draft PDP. No tracking, no ROI, no guessing."""
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, "<p>Some completely different text the merchant typed by mistake.</p>")

    result = _check(migrated_instance, fx, adapter)
    assert result.status == free.NOT_FOUND_ON_PAGE
    assert "couldn't find the new description" in result.message
    assert "Nothing has been recorded" in result.message
    assert result.version is None

    with build_sessionmaker(migrated_instance.engine)() as db:
        kinds = [
            v.kind for v in db.scalars(select(PdpVersion).where(PdpVersion.pdp_id == fx.pdp_id))
        ]
        assert kinds == ["baseline"]  # nothing reached history
        assert (
            db.scalar(
                select(UsageEvent).where(
                    UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
                )
            )
            is None
        )
        # The failed check is still auditable — the merchant asked, pdpd answered, it's on record.
        actions = [
            a.action for a in db.scalars(select(AuditLog).where(AuditLog.store_id == fx.store_id))
        ]
        assert "pdp.free_publish.check_failed" in actions


def test_never_checked_means_nothing_reaches_history(migrated_instance):
    """The merchant copies, pastes, and never comes back: history stays untouched."""
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, CLEAN_CANDIDATE)  # the paste really happened...

    with build_sessionmaker(migrated_instance.engine)() as db:  # ...but no check ran
        kinds = [
            v.kind for v in db.scalars(select(PdpVersion).where(PdpVersion.pdp_id == fx.pdp_id))
        ]
        assert kinds == ["baseline"]


def test_headless_page_is_cannot_verify_not_a_failed_paste(migrated_instance):
    """The ruled distinction (spec 01 §7): a page pdpd cannot read is not a paste that missed."""
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter(transport=MockShopifyTransport(headless_gids=(_GID,)))
    _prepare(migrated_instance, fx)
    _paste(adapter, CLEAN_CANDIDATE)

    result = _check(migrated_instance, fx, adapter)
    assert result.status == free.CANNOT_VERIFY
    assert "can't verify this page" in result.message
    assert "may well have worked" in result.message  # not blamed on the merchant
    assert result.version is None


def test_clean_pages_cost_zero_model_calls(migrated_instance):
    """The judge-cost claim on the free path: a clean rewrite never reaches the model tier."""
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    gateway = CountingGateway()
    adapter = MockShopifyAdapter()

    _prepare(migrated_instance, fx, gateway=gateway)
    _paste(adapter, CLEAN_CANDIDATE)
    result = _check(migrated_instance, fx, adapter, gateway=gateway)

    assert result.status == free.VERIFIED
    assert gateway.calls == 0, "tier 1 decided a clean page — no escalation should have happened"


# --- regression: verification must measure the merchant's *delta* (round-1 F1) ------------------
# A ~800-character body, which is what a real product description looks like. At this length a
# small edit is a rounding error to whole-value containment — an untouched page still "contains"
# ~95% of the candidate — so containment alone reported `verified` and committed a published
# version for a page the merchant had never pasted into. The short (~125 char) fixtures above
# missed it entirely: on those, a one-phrase edit happens to land just under the threshold, so
# the assertion passed on an artifact of fixture length rather than on behaviour.
REALISTIC_BASELINE = (
    "<p>The Nordic wool throw is woven from long-staple Gotland wool on a shuttle loom in a mill "
    "that has run since 1892. It weighs 2.4 kilograms, which is heavy enough to sit still on a "
    "sofa and warm enough to sleep under in an unheated room. The weave is a four-shaft twill, "
    "tight enough that it sheds a spilled drink before it soaks, and the selvedge is finished by "
    "hand so it will not unravel where a machine-locked edge would. Wash it cold on wool cycle "
    "or, better, air it outside on a frosty morning and let the cold do the work. It will felt "
    "very slightly over the first year and then stop, which is the point at which most owners "
    "say it became theirs. Every throw carries a small woven tag with the loom number and the "
    "year, and the colour is undyed: the greys and browns are the fleece.</p>"
)
REALISTIC_CANDIDATE = REALISTIC_BASELINE.replace(
    "heavy enough to sit still", "weighty enough to stay put"
)


def _kinds(engine, pdp_id):
    with build_sessionmaker(engine)() as db:
        return [
            v.kind
            for v in db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == pdp_id)
                .order_by(PdpVersion.live_from.asc())
            )
        ]


def test_a_realistic_edit_that_was_never_pasted_is_never_verified(migrated_instance):
    """The round-1 blocking defect, end to end: edited, live page untouched, nothing recorded.

    The merchant copied, went away, and never pasted. The honest answer is "we couldn't find it"
    — never a published version, and never "your live page is showing the new description."
    """
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=REALISTIC_CANDIDATE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)  # the live page shows the OLD copy, unchanged
    _prepare(migrated_instance, fx)

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.NOT_FOUND_ON_PAGE, (
        f"an unpasted edit reported {result.status!r} — the false success is back"
    )
    assert result.verified is False and result.version is None
    assert "couldn't find the new description" in result.message
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


def test_the_same_realistic_edit_verifies_once_it_is_actually_pasted(migrated_instance):
    """The true-positive arm — the fix must not buy its honesty with false refusals."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=REALISTIC_CANDIDATE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)
    _prepare(migrated_instance, fx)
    _paste(adapter, REALISTIC_CANDIDATE)  # now the merchant really does it

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.VERIFIED, result.message
    assert result.version is not None
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline", "published"]


def test_a_truncated_paste_is_not_verified(migrated_instance):
    """A paste missing its last 10% still scores ~0.90 on whole-value containment — and drops the
    tail, which is exactly where the review widget and the structured data live."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=REALISTIC_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, REALISTIC_CANDIDATE[: int(len(REALISTIC_CANDIDATE) * 0.9)])

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.NOT_FOUND_ON_PAGE, result.message
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


def test_a_deletion_the_merchant_never_made_is_not_verified(migrated_instance):
    """An edit that only *removes* copy adds no new wording, so only the removed half catches it."""
    shortened = REALISTIC_BASELINE.replace(
        "Every throw carries a small woven tag with the loom number and the year, and the "
        "colour is undyed: the greys and browns are the fleece.",
        "",
    )
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=shortened)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)  # the copy the merchant meant to delete is still live
    _prepare(migrated_instance, fx)

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.NOT_FOUND_ON_PAGE, result.message
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


def test_an_edit_no_page_read_can_see_is_cannot_verify_not_verified(migrated_instance):
    """A markup-only change leaves nothing observable on the rendered page.

    Whole-value containment would have "verified" it against a page nobody touched. The honest
    answer is that pdpd cannot confirm it — and, per the ruled distinction, that is *not* the
    merchant being told their paste failed.
    """
    restyled = REALISTIC_BASELINE.replace("<p>", '<p class="lede">')
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=restyled)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)
    _prepare(migrated_instance, fx)

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.CANNOT_VERIFY
    assert "may well have worked" in result.message  # never blamed on the merchant
    assert result.version is None
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


# --- regression: text on the page somewhere is not the paste landing (round-2 F3) ---------------
# The narrower survivor of the round-1 defect. `added_found` scores the edit's new shingles by set
# membership, so appending text the theme *already renders somewhere else* — the shipping line in
# the announcement bar, the returns window in a tab, the warranty note in the footer — finds every
# added shingle on a page the merchant never touched. Only the two windows spanning the join are
# genuinely new, so the ratio tends to (n-2)/n and clears any fixed threshold once the append is
# long enough. The trigger is ordinary merchant behaviour, not adversarial input: the copy
# merchants most often append to a description is exactly their theme's boilerplate.
#
# This is checked through the wired free path against the mock storefront, whose theme chrome
# carries that boilerplate. A mock that renders `<main>` plus the description alone cannot host
# the duplicate text at all, so the defect would be invisible here — the page shape is part of
# what is under test.
_THEME_ECHO = (
    "Free shipping on every order over fifty dollars, and free returns for thirty days, "
    "no questions asked."
)
APPENDED_CANDIDATE = REALISTIC_BASELINE.replace("</p>", f" {_THEME_ECHO}</p>")


def test_appending_the_themes_own_boilerplate_does_not_verify_an_untouched_page(migrated_instance):
    """The round-2 blocking defect, end to end: nothing pasted, so nothing recorded.

    Without the positional check this committed a ``kind=published`` /
    ``provenance=verified_paste`` row, closed the predecessor, filed a diff, billed a publish
    meter event, and told the merchant their live page was showing the new description — minting
    an "edited" SKU that was never edited on the live store.
    """
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=APPENDED_CANDIDATE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)  # the live page still shows the OLD copy
    _prepare(migrated_instance, fx)

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.NOT_FOUND_ON_PAGE, (
        f"an unpasted append of theme boilerplate reported {result.status!r}"
    )
    assert result.verified is False and result.version is None
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


def test_no_meter_event_is_billed_for_the_unpasted_append(migrated_instance):
    """The consequence half: an unverified check must not bill a publish."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=APPENDED_CANDIDATE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)
    _prepare(migrated_instance, fx)

    _check(migrated_instance, fx, adapter)

    with build_sessionmaker(migrated_instance.engine)() as db:
        assert db.scalars(select(UsageEvent)).all() == []


def test_the_same_append_verifies_once_the_merchant_actually_pastes_it(migrated_instance):
    """The true-positive arm — and the theme's own copy of that boilerplate is still on the page,
    which is precisely what makes the two cases hard to tell apart."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=APPENDED_CANDIDATE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)
    _prepare(migrated_instance, fx)
    _paste(adapter, APPENDED_CANDIDATE)  # now it really is in the description

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.VERIFIED, result.message
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline", "published"]


# --- regression: a repeat check is not a repeat publish (round-1 F2) ----------------------------
def test_repeat_checks_never_pile_up_duplicate_published_versions(migrated_instance):
    """Every successful check used to append another published row, close the previous one, and
    file an empty diff of the body against itself — four checks, four rows. Now: one row, and an
    honest "already recorded" for every check after the first."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=REALISTIC_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, REALISTIC_CANDIDATE)

    first = _check(migrated_instance, fx, adapter)
    assert first.status == free.VERIFIED

    for _ in range(3):
        again = _check(migrated_instance, fx, adapter)
        assert again.status == free.ALREADY_PUBLISHED, again.message
        assert again.verified is False  # nothing new was recorded...
        assert again.settled is True  # ...but the change *is* live and on record
        assert "nothing new to record" in again.message

    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline", "published"]

    with build_sessionmaker(migrated_instance.engine)() as db:
        meters = list(
            db.scalars(
                select(UsageEvent).where(
                    UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
                )
            )
        )
        assert len(meters) == 1, "a repeat check billed a second publish"


def test_checking_a_version_that_is_already_the_live_baseline_records_nothing(migrated_instance):
    """The merchant checks without having changed anything — an answer, not a published row."""
    fx = _seed(migrated_instance.engine, baseline=REALISTIC_BASELINE, candidate=REALISTIC_BASELINE)
    adapter = MockShopifyAdapter()
    _paste(adapter, REALISTIC_BASELINE)
    _prepare(migrated_instance, fx)

    result = _check(migrated_instance, fx, adapter)

    assert result.status == free.ALREADY_PUBLISHED
    assert result.version is None  # a baseline is not a published version
    assert "Change something first" in result.message
    assert _kinds(migrated_instance.engine, fx.pdp_id) == ["baseline"]


# --- the free-tier honesty rule (issue #64) ---------------------------------------------------
def test_unverified_copy_creates_no_metrics_baseline_or_tracked_sku(migrated_instance):
    """An unverified clipboard copy must never start a baseline or a tracked SKU (issue #64).

    Even with an adapter available at copy time (which does capture the pristine *content*
    baseline), the metrics baseline and the tracked-SKU membership stay uncreated: on free they
    only ever come into being at a verified paste — the one publish pdpd can attribute.
    """
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter()
    with build_sessionmaker(migrated_instance.engine)() as db:
        free.prepare_clipboard(
            db,
            store_id=fx.store_id,
            pdp_id=fx.pdp_id,
            user_id=fx.user_id,
            blobs=migrated_instance.seams.blobs,
            gateway=StubModelGateway(),
            adapter=adapter,
        )
        db.commit()

    with build_sessionmaker(migrated_instance.engine)() as db:
        assert (
            metrics_baseline_service.metrics_baseline_for(
                db, store_id=fx.store_id, pdp_id=fx.pdp_id
            )
            is None
        )
        assert tracked_sku_service.is_tracked(db, store_id=fx.store_id, pdp_id=fx.pdp_id) is False


def test_verified_paste_creates_the_metrics_baseline_and_tracks_the_sku(migrated_instance):
    """A verified paste — and only it — starts the baseline and tracks the SKU (issue #64)."""
    fx = _seed(migrated_instance.engine, baseline=CLEAN_BASELINE, candidate=CLEAN_CANDIDATE)
    adapter = MockShopifyAdapter()
    _prepare(migrated_instance, fx)
    _paste(adapter, CLEAN_CANDIDATE)

    result = _check(migrated_instance, fx, adapter)
    assert result.status == free.VERIFIED, result.message

    with build_sessionmaker(migrated_instance.engine)() as db:
        assert (
            metrics_baseline_service.metrics_baseline_for(
                db, store_id=fx.store_id, pdp_id=fx.pdp_id
            )
            is not None
        )
        # Published through pdpd (via a verified paste) → tracked as pdpd_published, on free.
        assert (
            tracked_sku_service.tracked_reason(db, store_id=fx.store_id, pdp_id=fx.pdp_id)
            == tracked_sku_service.PDPD_PUBLISHED
        )
