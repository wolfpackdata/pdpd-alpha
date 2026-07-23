"""Guardrail thresholds — **defaults in code, sized so no honest human hits one, editable by Ry**.

Spec 01 §19 requires the anti-abuse guardrails be *"editable by Ry via config file or admin
interface"*, and spec 06 §5 requires the thresholds *"live in a config file / admin interface
editable by Ry — never hard-coded"*. So this module carries the *mechanism* and the *default
numbers*, and reads overrides from a Ry-editable file at ``<data-dir>/config/guardrails.json``
(the same per-instance seam as :mod:`pdpd.auth.config`'s ``auth.json`` and
:mod:`pdpd.billing.rebate_config`'s ``billing.json`` — spec 07).

**The defaults are deliberately generous.** A guardrail is a backstop against abuse, not a quota,
so every default here is set an order of magnitude above what a real team of merchants does in a
minute. A person cannot type — and read the results of — hundreds of AI rewrites a minute, and a
person does not open dozens of bulk runs a minute; a script hammering the endpoint does both. The
number that stops the script is chosen to sit far above the human and far below the abuse.

**Only the two known actions are read from the file, and only their two integer knobs.** A
malformed or unknown key is ignored (never guessed at), and a non-positive knob is dropped back to
its code default — a guardrail a merchant could be *configured into hitting at zero* would be the
quota this is not.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from pdpd.config import InstanceConfig

GUARDRAIL_CONFIG_FILE = "guardrails.json"

#: The AI-rewrite turn (:mod:`pdpd.stores.editing`) — one model call over the store's catalog. The
#: parallel-NL-turns guardrail of spec 06 §5, keyed **per user** so one abusive seat is paused
#: without touching their teammates. 240 turns a minute is far above any human editing session (a
#: turn takes seconds to run and longer to read) and far below a script's hammering.
NL_TURN = "nl_turn"

#: Opening a bulk run (:mod:`pdpd.stores.bulk_setup`) — the parallel-jobs guardrail of spec 06 §5,
#: keyed **per store**. A merchant opens a handful of runs; 60 a minute is a backstop, not a budget.
BULK_RUN_OPEN = "bulk_run_open"


@dataclass(frozen=True)
class GuardrailRule:
    """One guardrail: at most ``limit`` events per ``window_seconds`` for a given key."""

    #: The event count at which the guardrail trips. The count **reaches** it to trip (``>=``), so
    #: ``limit`` events are allowed and the ``limit + 1``-th is paused.
    limit: int
    #: The rolling window, in seconds, the count is measured over.
    window_seconds: int
    #: ``"user"`` or ``"store"`` — carried into the refusal so a client can say *whose* activity was
    #: paused without inferring it from the endpoint.
    scope: str


#: The code defaults. Every number here is a **launch backstop**, not a measurement — a policy knob
#: Ry sets, which is why it is a constant with a citation rather than derived from anything.
_DEFAULTS: dict[str, GuardrailRule] = {
    NL_TURN: GuardrailRule(limit=240, window_seconds=60, scope="user"),
    BULK_RUN_OPEN: GuardrailRule(limit=60, window_seconds=60, scope="store"),
}


@dataclass(frozen=True)
class GuardrailConfig:
    """The resolved guardrails for one instance — the defaults, with any Ry override overlaid."""

    rules: dict[str, GuardrailRule]

    def rule(self, action: str) -> GuardrailRule | None:
        """The rule for ``action``, or ``None`` when no guardrail governs it."""
        return self.rules.get(action)


def default_guardrail_config() -> GuardrailConfig:
    """The code defaults, untouched by any file — the honest-human backstop as shipped."""
    return GuardrailConfig(rules=dict(_DEFAULTS))


def _override_rule(default: GuardrailRule, raw: object) -> GuardrailRule:
    """``default`` with any valid ``{limit, window_seconds}`` from ``raw`` overlaid.

    A non-object, a missing knob, a non-integer, a boolean (``True`` is an ``int`` in Python, and it
    is never a threshold), or a non-positive value each falls back to the default for that knob —
    so a malformed file loosens nothing silently and can never configure a guardrail down to a
    merchant-hitting zero. The scope is code's, never the file's: it names *whose* activity a rule
    governs, which is a property of the endpoint, not an operator knob.
    """
    if not isinstance(raw, dict):
        return default
    limit = raw.get("limit")
    window = raw.get("window_seconds")
    good_limit = isinstance(limit, int) and not isinstance(limit, bool) and limit > 0
    good_window = isinstance(window, int) and not isinstance(window, bool) and window > 0
    return GuardrailRule(
        limit=limit if good_limit else default.limit,
        window_seconds=window if good_window else default.window_seconds,
        scope=default.scope,
    )


def load_guardrail_config(config: InstanceConfig) -> GuardrailConfig:
    """Read ``<data-dir>/config/guardrails.json`` over the code defaults.

    A missing, unreadable, or non-object file yields the code defaults unchanged. Only the two known
    actions are read; any other key in the file is ignored.
    """
    path = config.config_dir / GUARDRAIL_CONFIG_FILE
    rules = dict(_DEFAULTS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return GuardrailConfig(rules=rules)
    if not isinstance(raw, dict):
        return GuardrailConfig(rules=rules)
    for action, default in _DEFAULTS.items():
        if action in raw:
            rules[action] = _override_rule(default, raw[action])
    return GuardrailConfig(rules=rules)
