"""The port-collision retry that keeps a busy full suite deterministic (issue #108).

``free_port`` allocates a localhost port and closes the socket *before* Postgres binds it — a
bind-close-rebind race that, on a busy box (a second pytest instance, a dev's live pdpd, any
unrelated process), hands the same port to someone else and flakes roughly one real-Postgres test
per run. :func:`conftest.bring_up_free_ports` absorbs that: a cluster start-up that loses the port
race re-resolves fresh ports on the **same** data directory and retries, a bounded number of times.

This is **test infra only** — production port resolution (:func:`pdpd.config.resolve_config`,
spec 07) is deterministic and untouched; a launcher gets the exact port it asked for.

The component test proves the retry for real: it *occupies* a port, points a fresh instance's
``db_port`` straight at it, and asserts the instance still comes up (on a different port).
Counterfactual (D-025): the same config through a bare :func:`pdpd.runtime.bring_up` raises
``ClusterError`` — asserted here in the same test, so removing the retry from
``bring_up_free_ports`` makes the "comes up anyway" assertion fail.
"""

from __future__ import annotations

import socket

import pytest

from conftest import bring_up_free_ports, free_port, is_port_conflict
from pdpd.config import resolve_config
from pdpd.db.cluster import ClusterError
from pdpd.runtime import bring_up, tear_down


@pytest.mark.unit
def test_is_port_conflict_classifies_only_bind_collisions():
    """The signature match fires on a taken-port message, not on an unrelated cluster failure."""
    assert is_port_conflict(ClusterError("could not bind IPv4 address: Address already in use"))
    assert is_port_conflict(ClusterError("Only one usage of each socket address is normally ..."))
    assert is_port_conflict(ClusterError("could not create any TCP/IP sockets"))
    # A genuine, non-port failure must NOT be retried away.
    assert not is_port_conflict(ClusterError("initdb: error: directory is not empty"))
    assert not is_port_conflict(ClusterError("pg_ctl: could not find pg_ctl executable"))


def _occupy_a_port() -> tuple[socket.socket, int]:
    """Bind-and-listen a localhost port and keep it held, so a cluster start there must fail."""
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    return holder, holder.getsockname()[1]


@pytest.mark.component
def test_bring_up_retries_past_a_taken_db_port(tmp_path):
    """A collision on the resolved ``db_port`` is retried onto a fresh port — the instance comes up.

    Also pins the counterfactual: a bare ``bring_up`` on a config whose ``db_port`` is occupied
    raises ``ClusterError``, so the port really is blocked and the retry is doing the work.
    """
    holder, taken = _occupy_a_port()
    try:
        # --- counterfactual: bare bring_up cannot get past the taken port ---
        cf_config = resolve_config(data_dir=tmp_path / "cf", port=free_port(), db_port=taken)
        with pytest.raises(ClusterError):
            bring_up(cf_config)

        # --- the retry helper starts straight into the collision and still comes up ---
        config = resolve_config(data_dir=tmp_path / "live", port=free_port(), db_port=taken)
        runtime = bring_up_free_ports(config)
        try:
            assert runtime.cluster.is_running()
            # It moved off the occupied port onto a freshly resolved one.
            assert runtime.config.db_port != taken
            # Same data directory throughout — only the runtime port changed.
            assert runtime.config.data_dir == config.data_dir
        finally:
            tear_down(runtime)
    finally:
        holder.close()
