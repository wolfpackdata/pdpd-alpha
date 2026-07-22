"""Money: the meter's arithmetic, the caps, and the payment seam (spec 01 §15, spec 03 §5).

Three modules, and the split is deliberate:

* :mod:`pdpd.billing.pricing` — **the arithmetic, and nowhere else.** The forecast the user is
  shown before a run and the debit the meter writes during it are the same function called with
  different arguments. "The bulk pre-flight estimate and the cap forecast are the same numbers"
  (spec 01 §15) is therefore true by construction rather than by two implementations agreeing.
* :mod:`pdpd.billing.money` — the integer money type (micro-USD) and its formatting. Money is
  never a float in pdpd; a cent that rounds differently in the forecast than in the meter is
  exactly the class of bug §15 forbids.
* :mod:`pdpd.billing.stripe` — the payment seam: checkout-session creation and the
  signature-verified webhook. **Test mode only** until the go-live batch; a live key is refused.
"""

from __future__ import annotations
