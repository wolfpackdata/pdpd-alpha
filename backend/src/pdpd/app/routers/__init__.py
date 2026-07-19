"""HTTP routers for the pdpd backend.

Each module is one resource family from spec 06 §2. M0 unit 3 lands the account/session and
store-team surfaces; later units add catalog, editor, publish, versions, bulk, and the rest.
"""

from __future__ import annotations
