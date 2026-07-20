"""The adapter conformance suite (spec 04 §1, spec 09 §4).

One suite of interface-semantics tests that *any* :class:`~pdpd.adapters.interface.PlatformAdapter`
must pass — the measure of ADR 0001's "the platform is a plugin" claim, and the gate a new
adapter must clear. It runs against the mock Shopify adapter now; M9's BigCommerce adapter
reuses the very same base class (``conformance.base.AdapterConformanceSuite``) by supplying
its own ``make_adapter`` and probe values.
"""
