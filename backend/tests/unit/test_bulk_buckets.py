"""Bucket derivation — disjoint, non-empty, rising uncertainty, announced fallback (#75).

Pure-function tests over :func:`pdpd.stores.bulk_buckets.derive_buckets` (no database, no
platform). What is asserted is exactly what spec 01 §12.5 promises the user:

* every page lands in **exactly one** bucket and no bucket is empty;
* the buckets come from the catalog's natural breaks, tried in the spec's order;
* with no usable structure the plan falls back to size tranches **and says so**;
* the default order starts at the exemplar's own bucket and rises in *measured* uncertainty;
* an uncertainty pdpd cannot measure is ``None`` — absent, never a fabricated 0.0.
"""

from __future__ import annotations

import uuid

import pytest

from pdpd.stores.bulk_buckets import (
    CANDIDATE_DIMENSIONS,
    DEFAULT_TRANCHE_SIZE,
    DIMENSION_LABELS,
    PageFacts,
    derive_buckets,
    url_segment,
)

pytestmark = pytest.mark.unit


def _page(**kwargs) -> PageFacts:
    return PageFacts(pdp_id=uuid.uuid4(), **kwargs)


def _assert_partition(plan, pages) -> None:
    """The two structural guarantees, asserted together everywhere they are claimed."""
    seen: list[uuid.UUID] = []
    for bucket in plan.buckets:
        assert bucket.size > 0, "a bucket is never empty"
        seen.extend(bucket.pdp_ids)
    assert len(seen) == len(set(seen)), "buckets are disjoint — no page in two buckets"
    assert set(seen) == {p.pdp_id for p in pages}, "buckets cover the whole selection"


# --- dimension choice --------------------------------------------------------------------------
def test_vendor_break_partitions_the_selection():
    pages = [
        _page(vendor="Bosch", template_ref="pagefly"),
        _page(vendor="Bosch", template_ref="pagefly"),
        _page(vendor="Denso", template_ref="pagefly"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "vendor"
    assert plan.announced is False
    _assert_partition(plan, pages)
    assert sorted(b.value for b in plan.buckets) == ["Bosch", "Denso"]


def test_the_spec_order_wins_when_several_dimensions_are_usable():
    # Both tags and vendor split this set; tag comes first in spec 01 §12.5's own order.
    pages = [
        _page(tags=("brakes",), vendor="Bosch"),
        _page(tags=("filters",), vendor="Denso"),
    ]
    assert derive_buckets(pages).derivation == "tag"


def test_a_dimension_with_an_unmeasured_page_is_not_usable():
    """One page missing a vendor makes vendor unusable — pdpd does not invent an "other" bucket."""
    pages = [
        _page(vendor="Bosch", template_ref="a"),
        _page(vendor=None, template_ref="b"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "template"
    _assert_partition(plan, pages)


def test_a_single_valued_dimension_is_not_a_staged_rollout():
    """One bucket is not a rollout: a dimension every page shares is skipped for the next one."""
    pages = [
        _page(vendor="Bosch", product_type="Brake Pads"),
        _page(vendor="Bosch", product_type="Filters"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "product_type"
    assert len(plan.buckets) == 2


def test_multi_valued_tags_still_land_each_page_in_exactly_one_bucket():
    pages = [
        _page(tags=("brakes", "ceramic")),
        _page(tags=("ceramic", "brakes")),  # same set, different order — same bucket
        _page(tags=("filters",)),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "tag"
    _assert_partition(plan, pages)
    assert {b.value for b in plan.buckets} == {"brakes", "filters"}
    assert plan.notes, "the multi-value reduction is explained, not silent"


def test_collection_is_the_first_candidate_and_wins_when_it_is_the_best_break():
    """Issue #80: collection membership is a first-class candidate, tried before every other break.

    Both collection and tag split this set, and collection is first in spec 01 §12.5's order — so
    once pages carry collections it is the break pdpd chooses, which is the whole bucket-quality
    point of #80 (a Shopify merchant thinks in collections; buckets should too).

    **Counterfactual:** drop ``"collection"`` from ``CANDIDATE_DIMENSIONS`` (or from ``_value_for``)
    and this fails — derivation falls through to ``tag`` and the collection buckets vanish.
    """
    pages = [
        _page(collections=("Braking",), tags=("brakes",), template_ref="pf"),
        _page(collections=("Braking",), tags=("rotor",), template_ref="pf"),
        _page(collections=("Filters",), tags=("oil",), template_ref="pf"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "collection"
    assert "collection" in CANDIDATE_DIMENSIONS
    assert CANDIDATE_DIMENSIONS[0] == "collection", "collection is the first natural break tried"
    _assert_partition(plan, pages)
    assert {b.value for b in plan.buckets} == {"Braking", "Filters"}
    # Its finding names collection membership as the dimension it split by.
    assert "pdpd split this selection by collection membership" in plan.announcement


def test_a_multi_collection_page_lands_in_exactly_one_bucket_by_its_first_collection():
    """A product in several collections is grouped by its first collection alphabetically — the
    same single-primary reduction as multi-valued tags, so every page lands in one bucket.

    **Counterfactual:** if the multi-value reduction stopped being deterministic (e.g. picked an
    arbitrary collection) the partition and the recorded value would drift; here the page in
    {Braking, Sale} is grouped under ``Braking`` and the plan says so in a note.
    """
    pages = [
        _page(collections=("Sale", "Braking")),  # several collections; first alphabetically wins
        _page(collections=("Braking",)),
        _page(collections=("Filters",)),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "collection"
    _assert_partition(plan, pages)
    assert {b.value for b in plan.buckets} == {"Braking", "Filters"}
    braking = next(b for b in plan.buckets if b.value == "Braking")
    assert braking.size == 2, "the multi-collection page joined its first collection"
    assert plan.notes, "the multi-collection reduction is explained, not silent"


def test_a_collection_measured_but_not_covering_the_set_is_named_not_chosen():
    """Collection is measured on the pages that carry it, but a page with none makes it unusable —
    so it is named as *examined* (a finding may reference it) yet another dimension is chosen. This
    is the acceptance-flow shape: a selection mixing collection-covered and pathology pages.

    **Counterfactual:** revert ``collect_page_facts`` to never read collections and these pages
    would carry none, putting collection in ``dimensions_without_data`` — the pre-#80 state.
    """
    pages = [
        _page(collections=("Braking",), vendor="Bosch"),
        _page(collections=(), vendor="Denso"),  # a page in no collection blocks full coverage
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "vendor", "collection did not cover the set, so vendor is chosen"
    assert "collection" in plan.dimensions_with_data, "collection was measured on the covered page"
    assert "collection" not in plan.dimensions_without_data
    _assert_no_unmeasured_finding(plan)


def test_url_structure_is_a_natural_break():
    pages = [
        _page(url="https://s.example/products/a"),
        _page(url="https://s.example/products/b"),
        _page(url="https://s.example/pages/c"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "url"
    assert {b.value for b in plan.buckets} == {"/products/", "/pages/"}
    _assert_partition(plan, pages)


def test_url_segment_handles_a_bare_root_and_a_missing_url():
    assert url_segment("https://s.example/") == "/"
    assert url_segment(None) is None


# --- the announced size fallback -----------------------------------------------------------------
def test_no_usable_structure_falls_back_to_size_tranches_and_announces_it():
    # Every page identical in every dimension: nothing partitions it.
    pages = [
        _page(vendor="Bosch", product_type="Brake Pads", template_ref="pagefly", tags=("brakes",))
        for _ in range(5)
    ]
    plan = derive_buckets(pages, tranche_size=2)

    assert plan.derivation == "size_fallback"
    assert plan.announced is True
    assert "no usable structure" in plan.announcement
    assert all(b.derivation == "size_fallback" for b in plan.buckets)
    assert [b.size for b in plan.buckets] == [2, 2, 1]
    _assert_partition(plan, pages)


def _assert_no_unmeasured_finding(plan) -> None:
    """The announcement may name an unmeasured dimension only to say pdpd had no data for it."""
    assert set(plan.dimensions_with_data) & set(plan.dimensions_without_data) == set()
    assert set(plan.dimensions_with_data) | set(plan.dimensions_without_data) == set(
        CANDIDATE_DIMENSIONS
    )
    # A sentence may name an unmeasured dimension only to report the *absence* of the measurement.
    absence = ("no data for", "is unknown", "cannot measure", "no measured values")
    sentences = [s for s in plan.announcement.split(". ") if s.strip()]
    for dimension in plan.dimensions_without_data:
        label = DIMENSION_LABELS[dimension]
        for sentence in sentences:
            if label in sentence:
                assert any(phrase in sentence for phrase in absence), (dimension, sentence)


def test_the_fallback_announcement_names_only_dimensions_pdpd_measured():
    """A finding about a dimension pdpd never read is a fabrication, not a measurement.

    Collection membership is the live case here: these pages carry no collection membership, so the
    announcement must report it as unavailable rather than assert that collections do not split the
    catalog.
    """
    pages = [
        _page(url="https://s.example/products/a", template_ref="pagefly"),
        _page(url="https://s.example/products/b", template_ref="pagefly"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "size_fallback"
    assert plan.dimensions_with_data == ("url", "template")
    assert plan.dimensions_without_data == ("collection", "tag", "product_type", "vendor")
    assert "URL shape" in plan.announcement and "template" in plan.announcement
    assert "no data for collection membership" in plan.announcement
    assert "no collection, tag, URL shape, product type, vendor or template" not in (
        plan.announcement
    )
    _assert_no_unmeasured_finding(plan)


def test_a_selection_pdpd_measured_nothing_about_says_exactly_that():
    pages = [_page(), _page()]
    plan = derive_buckets(pages)

    assert plan.derivation == "size_fallback"
    assert plan.dimensions_with_data == ()
    assert plan.dimensions_without_data == CANDIDATE_DIMENSIONS
    assert "no measured values for any of the dimensions" in plan.announcement
    _assert_no_unmeasured_finding(plan)


def test_a_chosen_dimension_still_reports_what_was_unavailable():
    pages = [_page(vendor="Bosch"), _page(vendor="Denso")]
    plan = derive_buckets(pages)

    assert plan.derivation == "vendor"
    assert "collection" in plan.dimensions_without_data
    _assert_no_unmeasured_finding(plan)


def test_the_chosen_dimension_is_announced_as_a_procedure_not_a_ranking():
    """pdpd stops at the first usable dimension — so it may not claim the split is the *best* one.

    The copy called the chosen dimension "the catalog's clearest natural break here": a comparative
    claim across six dimensions, four of which pdpd had not measured at all here and two of which it
    never even looked at (the search stops at the first hit). "Clearest" is a ranking, and pdpd
    ranked nothing. What it may state is what it did: which dimension it split by, which ones it
    tried first and why they were not usable, which it had no data for, and where it stopped.

    **Counterfactual:** restore the old sentence — ``f"pdpd split this selection by {chosen}, the
    catalog's clearest natural break here ({len(buckets)} buckets). "`` — and this test fails on the
    superlative check, on the mechanism sentence, and on every "which dimensions" assertion.
    """
    pages = [
        _page(url="https://s.example/products/a", tags=("x",), vendor="Bosch", template_ref="pf"),
        _page(url="https://s.example/pages/b", tags=("x",), vendor="Denso", template_ref="shogun"),
    ]
    plan = derive_buckets(pages)
    announcement = plan.announcement

    # URL shape is the first candidate that both covers every page and yields >1 bucket.
    assert plan.derivation == "url"
    assert plan.dimensions_with_data == ("tag", "url", "vendor", "template")
    assert plan.dimensions_without_data == ("collection", "product_type")

    # No ranking claim survives, in any of its usual clothes.
    for superlative in ("clearest", "cleanest", "best", "strongest", "sharpest", "obvious"):
        assert superlative not in announcement.lower(), superlative

    # What it split by, and the procedure that chose it — a statement of what pdpd did.
    assert "pdpd split this selection by URL shape (2 ranges)" in announcement
    assert "stops at the first that has a value for every page" in announcement

    # Which dimensions were examined first, and the measured reason they were not used — with the
    # coverage the claim rests on, in counted pages (issue #76 carry-forward).
    assert "It measured tags (2 of 2 pages) first" in announcement
    assert "did not both cover every page and split it in two" in announcement

    # Which were never reached — named as unexamined, with no claim about how they compare.
    assert "pdpd stopped before vendor and template" in announcement
    assert "makes no claim about how this split compares with those" in announcement

    # And the ones it has no data for keep the no-finding caveat.
    assert "no data for collection membership and product type" in announcement
    _assert_no_unmeasured_finding(plan)


def test_the_size_fallback_is_deterministic():
    pages = [_page(sku=f"SKU-{i:03d}", vendor="Bosch") for i in range(7)]
    first = derive_buckets(pages, tranche_size=3)
    second = derive_buckets(list(reversed(pages)), tranche_size=3)

    assert [(b.value, b.pdp_ids) for b in first.buckets] == [
        (b.value, b.pdp_ids) for b in second.buckets
    ]


def test_default_tranche_size_is_used_when_unspecified():
    pages = [_page(vendor="Bosch") for _ in range(DEFAULT_TRANCHE_SIZE + 1)]
    plan = derive_buckets(pages)

    assert plan.derivation == "size_fallback"
    assert [b.size for b in plan.buckets] == [DEFAULT_TRANCHE_SIZE, 1]


def test_an_empty_selection_produces_no_buckets_and_says_so():
    plan = derive_buckets([])

    assert plan.buckets == ()
    assert "nothing to group" in plan.announcement


def test_the_plan_separates_dimensions_it_has_data_for_from_dimensions_it_weighed():
    """Issue #82, NB-4: one response must not read as if it disagrees with itself.

    ``dimensions_with_data`` answers *"did pdpd see any values here?"* — it is read for every
    candidate. The split search answers a different question and **stops at the first usable
    dimension**, so a dimension can truthfully be one pdpd holds data for and one it never weighed.
    Rendered side by side without that distinction, the announcement's *"pdpd stopped before
    vendor and template"* looked like a denial of ``dimensions_with_data``'s own list.

    The fix is a partition the surface can render: ``dimensions_considered`` (weighed) and
    ``dimensions_not_considered`` (has data, never reached) split ``dimensions_with_data`` exactly,
    and the second is precisely the set the announcement says pdpd stopped before.

    **Counterfactual:** populate the two new fields the pre-fix way — ``dimensions_with_data`` and
    ``()``, the single-field shape where the two ideas were conflated — and this fails on both the
    partition and the "stopped before" agreement.
    """
    pages = [
        _page(url="https://s.example/products/a", tags=("x",), vendor="Bosch", template_ref="pf"),
        _page(url="https://s.example/pages/b", tags=("x",), vendor="Denso", template_ref="shogun"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "url"
    # The partition: every dimension pdpd has data for is in exactly one of the two lists.
    assert set(plan.dimensions_considered) | set(plan.dimensions_not_considered) == set(
        plan.dimensions_with_data
    )
    assert set(plan.dimensions_considered) & set(plan.dimensions_not_considered) == set()
    # It weighed tag (covered but did not split) and url (the one it stopped on) — nothing past.
    assert plan.dimensions_considered == ("tag", "url")
    assert plan.dimensions_not_considered == ("vendor", "template")
    # And that second list is exactly what the prose means by "stopped before" — the two fields
    # now say the same thing instead of appearing to contradict each other.
    stopped_before = plan.announcement.split("pdpd stopped before ", 1)[1]
    for dimension in plan.dimensions_not_considered:
        assert DIMENSION_LABELS[dimension] in stopped_before, dimension
    for dimension in plan.dimensions_considered:
        assert DIMENSION_LABELS[dimension] not in stopped_before, dimension


def test_the_size_fallback_weighed_every_dimension_it_had_data_for():
    """The fallback is only reached by walking all six candidates, so nothing went unweighed.

    **Counterfactual:** set ``dimensions_not_considered=examined`` on the fallback branch and this
    fails — the fallback announcement states a finding about those dimensions, so claiming pdpd
    never weighed them would be NB-4's contradiction pointing the other way.
    """
    pages = [
        _page(url="https://s.example/products/a", template_ref="pagefly"),
        _page(url="https://s.example/products/b", template_ref="pagefly"),
    ]
    plan = derive_buckets(pages)

    assert plan.derivation == "size_fallback"
    assert plan.dimensions_considered == plan.dimensions_with_data == ("url", "template")
    assert plan.dimensions_not_considered == ()
    assert "pdpd stopped before" not in plan.announcement


# --- default order: the exemplar first, then rising uncertainty ----------------------------------
def test_default_order_starts_at_the_exemplars_bucket_then_rises_in_uncertainty():
    exemplar = _page(vendor="Bosch", template_ref="pagefly")
    pages = [
        exemplar,
        # All "pagefly" — most like the evidence page.
        _page(vendor="Denso", template_ref="pagefly"),
        _page(vendor="Denso", template_ref="pagefly"),
        # Half "pagefly".
        _page(vendor="Mahle", template_ref="pagefly"),
        _page(vendor="Mahle", template_ref="shogun"),
        # Nothing like it.
        _page(vendor="Wix", template_ref="shogun"),
    ]
    plan = derive_buckets(pages, exemplar_pdp_id=exemplar.pdp_id)

    assert [b.value for b in plan.buckets] == ["Bosch", "Denso", "Mahle", "Wix"]
    assert [b.uncertainty for b in plan.buckets] == [0.0, 0.0, 0.5, 1.0]
    assert plan.buckets[0].is_exemplar_bucket is True
    assert sum(b.is_exemplar_bucket for b in plan.buckets) == 1


def test_uncertainty_is_absent_not_zero_when_the_exemplar_template_is_unknown():
    exemplar = _page(vendor="Bosch", template_ref=None)
    pages = [exemplar, _page(vendor="Denso"), _page(vendor="Denso")]
    plan = derive_buckets(pages, exemplar_pdp_id=exemplar.pdp_id)

    assert all(b.uncertainty is None for b in plan.buckets), "an unmeasurable number is absent"
    # Exemplar bucket still leads; the rest fall back to largest-first.
    assert [b.value for b in plan.buckets] == ["Bosch", "Denso"]
    assert "cannot measure" in plan.announcement


def test_without_an_exemplar_no_bucket_is_marked_as_one():
    pages = [_page(vendor="Bosch"), _page(vendor="Denso")]
    plan = derive_buckets(pages)

    assert not any(b.is_exemplar_bucket for b in plan.buckets)


def test_an_exemplar_outside_the_selection_does_not_invent_a_bucket():
    pages = [_page(vendor="Bosch", template_ref="pagefly"), _page(vendor="Denso")]
    plan = derive_buckets(pages, exemplar_pdp_id=uuid.uuid4())

    assert not any(b.is_exemplar_bucket for b in plan.buckets)
    _assert_partition(plan, pages)


# --- the announcement is a merchant's sentence, not pdpd's ---------------------------------------
#: The vocabulary the bulk surface may never use, mirrored from ``frontend/src/bulk/copy.ts``'s
#: ``FORBIDDEN_WORDS`` (``copy.test.ts`` checks every string in that file against it).
#: ``announcement`` and ``notes`` escaped that check entirely: they are the server's words and the
#: SPA renders them **verbatim** on the ordering step, so the same rule has to hold here — or the
#: screen that calls these things *ranges* in every sentence it wrote carries a paragraph calling
#: them buckets.
_FORBIDDEN_WORDS = (
    "agent",
    "judge",
    "commit",
    "deploy",
    "fan-out",
    "fan out",
    "fans out",
    "fanning out",
    "exemplar",
    "escalation",
    "escalated",
    "tier 1",
    "tier 2",
    "bucket",
    "guarantee",
    "guaranteed",
    "we verified",
    "fully checked",
    "checked everything",
    "all pages are correct",
)


def _assert_merchant_native(text: str) -> None:
    found = [word for word in _FORBIDDEN_WORDS if word in text.lower()]
    assert not found, f"{found} in: {text}"


@pytest.mark.parametrize(
    "pages",
    [
        pytest.param([], id="empty-selection"),
        pytest.param([_page(vendor="Bosch"), _page(vendor="Denso")], id="a-natural-break"),
        pytest.param(
            [_page(vendor="Bosch", tags=("a", "b")), _page(vendor="Denso", tags=("c",))],
            id="a-dimension-with-a-tie-break-note",
        ),
        pytest.param([_page(), _page()], id="nothing-measured-at-all"),
        pytest.param(
            [
                _page(url="https://s.example/products/a", template_ref="pagefly"),
                _page(url="https://s.example/products/b", template_ref="pagefly"),
            ],
            id="the-size-fallback-with-measured-dimensions",
        ),
        pytest.param(
            [_page(vendor="Bosch", template_ref=None), _page(vendor="Denso")],
            id="an-unmeasurable-order",
        ),
    ],
)
def test_the_announcement_is_written_in_merchant_words(pages):
    """Every sentence the ordering screen renders verbatim, in the merchant's vocabulary.

    **Counterfactual:** put ``buckets`` back into any announcement or note — e.g. *"pdpd split this
    selection by product type (3 buckets)"* — and this fails. Before it existed the whole suite was
    green while step 3 of the happy path called ranges buckets.
    """
    plan = derive_buckets(pages)
    _assert_merchant_native(plan.announcement)
    for note in plan.notes:
        _assert_merchant_native(note)


def test_the_tag_tie_break_note_is_actually_produced():
    """The parametrised case above is only worth anything if a note is really there to check."""
    pages = [_page(vendor="Bosch", tags=("a", "b")), _page(vendor="Denso", tags=("c",))]
    plan = derive_buckets(pages)

    assert plan.notes, "no note was produced, so the vocabulary check over notes was vacuous"
