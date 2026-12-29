"""Tests for scripts.recompute_property_stats pure helpers.

Hermetic: the id-batching arithmetic, the fake-conn execution order, and the
static validity of every SQL constant's `%`-placeholders are exercised here; the
SQL's runtime semantics + DB I/O are verified out-of-band via the Supabase MCP
after the migrations apply.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from scraper import job_lease
from scraper.db import STAMP_DERIVED_ARTIFACT_SQL
from scripts.recompute_property_stats import (
    _attach_stragglers,
    _batch_ranges,
    _drain_dirty,
    properties_changed,
)


_INTERVAL_UNITS = {"s": 1, "sec": 1, "second": 1, "seconds": 1,
                   "min": 60, "mins": 60, "minute": 60, "minutes": 60,
                   "h": 3600, "hour": 3600, "hours": 3600}


def _interval_seconds(interval: str) -> int:
    """Parse the PG interval literals this module ships as constants
    (`"10min"`, `"15 minutes"`) so the sizing guards can DERIVE their arithmetic
    from them instead of restating the number and drifting."""
    import re

    m = re.fullmatch(r"(\d+)\s*([a-z]+)", interval.strip())
    assert m, f"unparseable interval literal {interval!r}"
    return int(m[1]) * _INTERVAL_UNITS[m[2]]


def test_interval_parser_reads_both_spellings_used_in_the_module():
    assert _interval_seconds("10min") == 600
    assert _interval_seconds("15 minutes") == 900
    assert _interval_seconds("2h") == 7200


def test_empty_when_no_properties():
    assert list(_batch_ranges(0, 2000)) == []


def test_invalid_batch_size_yields_nothing():
    assert list(_batch_ranges(100, 0)) == []


def test_half_open_ranges_cover_exact_multiple():
    assert list(_batch_ranges(4, 2)) == [(1, 3), (3, 5)]


def test_last_range_overshoots_to_cover_remainder():
    assert list(_batch_ranges(5, 2)) == [(1, 3), (3, 5), (5, 7)]


def test_every_id_lands_in_exactly_one_range():
    max_id, batch = 71_556, 2000
    seen = 0
    for lo, hi in _batch_ranges(max_id, batch):
        # half-open [lo, hi); count the ids in [lo, min(hi-1, max_id)]
        seen += min(hi - 1, max_id) - lo + 1
    assert seen == max_id


def test_a_resumed_walk_starts_its_ranges_at_the_cursor():
    assert list(_batch_ranges(6000, 2000, 2001)) == [(2001, 4001), (4001, 6001)]
    assert list(_batch_ranges(6000, 2000, 6001)) == []


class _Cur:
    def __init__(self, conn: "_FakeConn") -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []
        self.rowcount = 0

    def __enter__(self) -> "_Cur":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        s = " ".join(sql.split())
        self._conn.executed.append((s, params))
        if "scheduled_jobs" in s and ("RETURNING" in s or "FOR UPDATE" in s):
            self._rows = list(self._conn.lease_rows)
            self.rowcount = len(self._rows)
            return
        for predicate, rows in self._conn.script:
            if predicate(s):
                self._rows = list(rows)
                self.rowcount = len(rows)
                return
        self._rows = []
        self.rowcount = 0

    def fetchone(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _FakeConn:
    autocommit = False
    info = SimpleNamespace(transaction_status=psycopg.pq.TransactionStatus.IDLE)

    def __init__(self, script: list[tuple[Any, list[tuple[Any, ...]]]] | None = None) -> None:
        self.script = script or []
        self.executed: list[tuple[str, Any]] = []
        # The `scheduled_jobs` lease row's answer to a take, renewal, fence or release: empty is a refusal.
        self.lease_rows: list[tuple[Any, ...]] = [(1,)]

    def cursor(self) -> _Cur:
        return _Cur(self)

    def transaction(self) -> "_FakeTxn":
        return _FakeTxn()


class _FakeTxn:
    def __enter__(self) -> "_FakeTxn":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


def _sqls(conn: _FakeConn) -> list[str]:
    return [e[0] for e in conn.executed]


def _find(conn: _FakeConn, needle: str) -> tuple[str, Any] | None:
    return next((e for e in conn.executed if needle in e[0]), None)


_STRAGGLERS = (lambda s: s == "SELECT id FROM listings WHERE property_id IS NULL LIMIT %(limit)s",
               [(11,), (12,)])
_BORN = (lambda s: "INSERT INTO properties" in s, [(101,), (102,)])


class _TxnMarkingConn(_FakeConn):
    """_FakeConn that records BEGIN/COMMIT markers, so a test can assert which
    statements share one transaction."""

    def transaction(self) -> Any:
        conn = self

        class _Txn:
            def __enter__(self) -> Any:
                conn.executed.append(("BEGIN", None))
                return self

            def __exit__(self, *exc: Any) -> None:
                conn.executed.append(("COMMIT", None))

        return _Txn()


def test_attach_stragglers_births_and_recomputes_them_in_one_transaction() -> None:
    """One bare INSERT per straggler (the one birth path) and the normal recompute of the new
    properties, all-or-nothing: db.run_resilient REPLAYS this op, and a replay must find the
    stragglers unlinked, never a linked bare row Browse could show. No spatial link, no dirty
    enqueue, and no native-id backfill (migration 314's validated CHECK left it nothing)."""
    from scraper.db import NEW_SINGLETONS_SQL

    conn = _TxnMarkingConn([_STRAGGLERS, _BORN])
    assert _attach_stragglers(conn) == 2
    order = _sqls(conn)
    birth = next(i for i, s in enumerate(order) if "INSERT INTO properties" in s)
    recompute = next(i for i, s in enumerate(order) if "WITH batch AS" in s)
    assert order[0] == "BEGIN" and birth < recompute and order[-1] == "COMMIT"
    assert order[birth] == " ".join(NEW_SINGLETONS_SQL.split())
    assert conn.executed[birth][1] == {"ids": [11, 12]}
    assert conn.executed[recompute][1] == {"ids": [101, 102]}
    assert not any("ST_DWithin" in s or "INSERT INTO dirty_properties" in s
                   or "source_id_native" in s or "lock_timeout" in s for s in order)


def test_attach_without_stragglers_writes_nothing():
    conn = _FakeConn()
    assert _attach_stragglers(conn) == 0
    assert not any("INSERT INTO properties" in s or "WITH batch AS" in s for s in _sqls(conn))


def test_attach_is_bounded_and_browse_syncs_its_births(monkeypatch: Any) -> None:
    """All nine portals land new rows NULL, so one attach must take a bounded slice (a backlog
    after a worker freeze would otherwise birth, recompute and browse-sync everything in one
    transaction), and the births reach Browse on this lane's cadence, not the next rebuild."""
    import scripts.recompute_property_stats as rps

    synced: list[list[int]] = []
    monkeypatch.setattr(rps, "sync_browse_list", lambda _c, ids: synced.append(list(ids)))
    conn = _FakeConn([
        (lambda s: s.startswith("SELECT id FROM listings WHERE property_id IS NULL"), [(11,)]),
        (lambda s: "INSERT INTO properties" in s, [(101,)]),
    ])

    assert _attach_stragglers(conn, limit=1) == 1

    select = _find(conn, "SELECT id FROM listings WHERE property_id IS NULL")
    assert select is not None and select[1] == {"limit": 1}
    assert "ORDER BY" not in select[0]
    assert synced == [[101]]
    assert rps.STRAGGLER_BATCH == 2000


def test_attach_brings_its_births_current_through_properties_changed(monkeypatch: Any) -> None:
    """A birth's after-step is THE after-step of the drain and the identity writers (recompute,
    broker book, Browse patch), never a hand-rolled copy: it runs once over the born
    ids, inside the birth's transaction and under the batch ceiling the attach has always had."""
    import scripts.recompute_property_stats as rps

    calls: list[list[int]] = []

    def after_step(c: Any, ids: Any) -> None:
        calls.append(list(ids))
        c.executed.append(("AFTER-STEP", None))

    monkeypatch.setattr(rps, "properties_changed", after_step)
    conn = _TxnMarkingConn([_STRAGGLERS, _BORN])

    assert _attach_stragglers(conn) == 2

    order = _sqls(conn)
    assert calls == [[101, 102]]
    birth = next(i for i, s in enumerate(order) if "INSERT INTO properties" in s)
    ceiling = order.index(f"SET LOCAL statement_timeout = '{rps._BATCH_STATEMENT_TIMEOUT}'")
    assert order[0] == "BEGIN" and birth < ceiling < order.index("AFTER-STEP")
    assert order[-1] == "COMMIT"
    assert not any("WITH batch AS" in s or "browse_list" in s for s in order)


class _DrainCur:
    def __init__(self, conn: "_DrainConn") -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> "_DrainCur":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        s = " ".join(sql.split())
        self._conn.executed.append((s, params))
        if s.startswith("DELETE FROM dirty_properties"):
            self._conn.deleted.append((params["ids"], params["marks"]))
            self._rows = []
        elif "SELECT property_id, marked_at FROM dirty_properties" in s:
            self._rows = self._conn.batches.pop(0) if self._conn.batches else []
        elif "WITH batch AS" in s:  # scoped recompute
            self._conn.recomputed.append(params["ids"])
            self._rows = []
        elif "scheduled_jobs" in s:  # a renewal or the fence, granted
            self._rows = [(1,)]
        elif s == "SELECT now()":
            self._rows = [("CUTOFF",)]
        else:
            self._rows = []

    def fetchone(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _DrainConn:
    autocommit = False
    info = _FakeConn.info

    def __init__(self, batches: list[list[tuple[Any, ...]]]) -> None:
        self.batches = list(batches)
        self.executed: list[tuple[str, Any]] = []
        self.recomputed: list[list[int]] = []
        self.deleted: list[tuple[list[int], Any]] = []

    def cursor(self) -> _DrainCur:
        return _DrainCur(self)

    def transaction(self) -> Any:
        conn = self

        class _Txn:
            def __enter__(self) -> Any:
                conn.executed.append(("BEGIN", None))
                return self

            def __exit__(self, *exc: Any) -> None:
                conn.executed.append(("COMMIT", None))

        return _Txn()


# One drain slice, in order: the after-step inside ONE bounded transaction under the drain's own
# lock-wait ceiling (the rollup, the broker book, the Browse patch in its own savepoint), then the
# dequeue outside it.
_SLICE = ("BEGIN", "SET LOCAL statement_timeout", "SET LOCAL lock_timeout", "WITH batch AS",
          "WITH spells AS", "BEGIN", "DELETE FROM browse_list", "INSERT INTO browse_list", "COMMIT",
          "COMMIT", "DELETE FROM dirty_properties")


def _steps(executed: list[tuple[str, Any]]) -> list[str]:
    return [next(p for p in _SLICE if s.startswith(p)) for s, _ in executed
            if s.startswith(_SLICE)]


def test_drain_dirty_recomputes_each_batch_then_terminates():
    conn = _DrainConn([[(7, "t1"), (8, "t1")], [(9, "t2")], []])
    total = _drain_dirty(conn, batch_size=2, cutoff="CUTOFF")
    assert total == 3
    assert conn.recomputed == [[7, 8], [9]]
    # each dequeue is a compare-and-set on the marks the slice claimed, never the run cutoff
    assert conn.deleted == [([7, 8], ["t1", "t1"]), ([9], ["t2"])]
    # each slice: recompute and broker book under the raised ceiling and the 5 s lock wait, Browse
    # patch, then dequeue
    assert _steps(conn.executed) == list(_SLICE) * 2
    assert "SET LOCAL lock_timeout = '5s'" in _sqls(conn)
    assert [p for s, p in conn.executed if s.startswith("DELETE FROM browse_list")] == [
        ([7, 8],), ([9],)]


def test_properties_changed_recomputes_then_patches():
    """The identity writers' after-step is the drain's, minus the ceiling and the dequeue: it
    nests in the caller's transaction and inherits the caller's timeouts."""
    conn = _FakeConn()
    properties_changed(conn, [9, 3, None, 9, 3])
    assert _steps(conn.executed) == ["WITH batch AS", "WITH spells AS", "DELETE FROM browse_list",
                                     "INSERT INTO browse_list"]
    assert len(conn.executed) == 4
    assert [p for _s, p in conn.executed] == [{"ids": [3, 9]}, {"ids": [3, 9]}, ([3, 9],), ([3, 9],)]
    assert not any("statement_timeout" in s or "lock_timeout" in s or "dirty_properties" in s
                   for s in _sqls(conn))


def test_properties_changed_with_no_ids_runs_nothing():
    conn = _FakeConn()
    properties_changed(conn, [])
    properties_changed(conn, [None])
    assert conn.executed == []


def test_drain_dirty_empty_queue_is_noop():
    conn = _DrainConn([[]])
    assert _drain_dirty(conn, 100, "C") == 0
    assert conn.recomputed == []
    assert conn.deleted == []


class _MainConn(_FakeConn):
    """Context-manager conn for driving main(): serves the cutoff SELECT (the
    lease is granted), records the rest."""

    def __init__(self) -> None:
        super().__init__([(lambda s: s == "SELECT now()", [("CUTOFF",)])])

    def __enter__(self) -> "_MainConn":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False


def _run_main(monkeypatch: Any, argv: list[str]) -> list[str]:
    import sys

    import scripts.recompute_property_stats as rps

    calls: list[str] = []
    monkeypatch.setenv("SUPABASE_DB_URL", "postgres://test")
    monkeypatch.setattr(sys, "argv", ["recompute_property_stats", *argv])
    # Patch db.connect, not sys.modules["psycopg"]: main() now opens the
    # connection through scraper.db.connect (keepalives + handshake retry), which
    # captured psycopg at ITS import time, so a sys.modules swap no longer
    # intercepts it — it would reach the network and burn the retry budget.
    monkeypatch.setattr(rps.db, "connect", lambda *a, **k: _MainConn())
    monkeypatch.setattr(
        rps, "_attach_stragglers", lambda c, **k: calls.append("attach") or 0)
    monkeypatch.setattr(
        rps, "_drain_dirty",
        lambda c, bs, cutoff, hold=None: calls.append("drain") or 0)
    monkeypatch.setattr(rps, "_settle_fresh", lambda c, hold=None: calls.append("settle") or 0)
    monkeypatch.setattr(rps, "_reconcile_childless", lambda c: 0)
    monkeypatch.setattr(rps, "_max_property_id", lambda c: 0)
    assert rps.main() == 0
    return calls


def test_incremental_runs_attach_then_drain_then_settle(monkeypatch: Any) -> None:
    """--incremental (the */5 cron) runs attach -> dirty drain -> settle, in that order,
    O(changes) each pass."""
    assert _run_main(monkeypatch, ["--incremental"]) == ["attach", "drain", "settle"]


def test_full_mode_skips_the_dirty_drain(monkeypatch: Any) -> None:
    """The daily full sweep recomputes every property instead of draining the queue, and never
    settles: the stamp is the incremental pass's alone."""
    calls = _run_main(monkeypatch, [])
    assert calls == ["attach"]


def test_full_sweep_attaches_bounded_batches_until_one_comes_back_short(monkeypatch: Any) -> None:
    import scripts.recompute_property_stats as rps

    sizes = iter([rps.STRAGGLER_BATCH, rps.STRAGGLER_BATCH, 7])
    calls = _run_main(monkeypatch, [])
    assert calls == ["attach"]          # an empty backlog is one pass
    monkeypatch.setattr(rps, "_attach_stragglers", lambda c, **k: calls.append("attach") or next(sizes))
    calls.clear()
    assert rps.main() == 0
    assert calls == ["attach", "attach", "attach"]


def test_every_resolved_sql_constant_has_valid_placeholders():
    """All `*_SQL` attributes — including the `.replace()`-derived executors —
    must pass psycopg's placeholder parser.

    The fakes above record SQL without parsing it (which is why a prose `~2%` in
    `_RECOMPUTE_BATCH_SQL` once shipped green and broke property maintenance +
    every merge). This module is uniquely exposed: `_RECOMPUTE_SCOPED_SQL` is
    derived from `_RECOMPUTE_BATCH_SQL` at import time, so it can't be
    statically inspected — only validated after it resolves. The repo-wide AST guard (tests/test_sql_placeholders.py) covers the
    base constants; this covers the derived family that actually executes.
    """
    import scripts.recompute_property_stats as rps

    split = pytest.importorskip("psycopg._queries")._split_query
    names = [n for n in dir(rps) if n.endswith("_SQL") and isinstance(getattr(rps, n), str)]
    assert {"_RECOMPUTE_BATCH_SQL", "_RECOMPUTE_SCOPED_SQL", "_SETTLE_SQL"} <= set(names)
    assert not hasattr(rps, "_RECOMPUTE_ONE_SQL") and not hasattr(rps, "recompute_one")
    for name in names:
        split(getattr(rps, name).encode())  # raises ProgrammingError on a bad `%`


# --- run_incremental_pass (the shared GH-cron / worker-lane implementation) ----


# FakeConn script: the cutoff now() and the dirty claim (empty queue), so a pass runs end-to-end
# without a database; the lease is `_FakeConn.lease_rows`.
_PASS_SCRIPT = (
    (lambda s: s == "SELECT now()", [("2026-07-08T00:00:00+00:00",)]),
    (lambda s: "FROM dirty_properties" in s and "SELECT" in s, []),
    _STRAGGLERS,
    _BORN,
)
_TAKE = "UPDATE scheduled_jobs j SET lease_holder = %(holder)s"
_RENEWAL = "UPDATE scheduled_jobs SET lease_expires_at"
_RELEASE = "SET lease_holder = NULL"


def test_run_incremental_pass_runs_all_phases_and_unlocks():
    from scripts.recompute_property_stats import run_incremental_pass

    conn = _FakeConn(script=_PASS_SCRIPT)
    stats = run_incremental_pass(conn, batch_size=500)
    assert stats["skipped"] is False
    # every phase of the incremental pass ran...
    assert _find(conn, "INSERT INTO properties")  # straggler attach
    assert _find(conn, "FROM dirty_properties")  # dirty drain claim
    # ...and the lease was released even on the happy path.
    assert _find(conn, _RELEASE)


def test_run_incremental_pass_skips_when_lease_held():
    from scripts.recompute_property_stats import run_incremental_pass

    conn = _FakeConn(script=_PASS_SCRIPT)
    conn.lease_rows = []
    stats = run_incremental_pass(conn, batch_size=500)
    assert stats == {"skipped": True, "attached": 0, "recomputed": 0, "settled": 0}
    # NOTHING ran: no attach, no recompute — and no release either
    # (we never held the lease; clearing it would release someone else's).
    sqls = _sqls(conn)
    assert not any("INSERT INTO properties" in s for s in sqls)
    assert not any(_RELEASE in s for s in sqls)


def test_run_incremental_pass_unlocks_on_failure():
    from scripts.recompute_property_stats import run_incremental_pass

    class _Boom(_FakeConn):
        def cursor(self):
            cur = super().cursor()
            orig = cur.execute

            def execute(sql, params=None):
                if "INSERT INTO properties" in sql:
                    raise RuntimeError("boom")
                return orig(sql, params)

            cur.execute = execute  # type: ignore[method-assign]
            return cur

    conn = _Boom(script=_PASS_SCRIPT)
    with pytest.raises(RuntimeError):
        run_incremental_pass(conn, batch_size=500)
    assert _find(conn, _RELEASE)


def test_the_pass_opens_by_queueing_what_the_cap_published_ahead_of_its_cutoff():
    """Rule 20's mark for the clock: the enqueue runs first, alone in its transaction under the drain's
    lock-wait ceiling (it reads browse_list, which a rebuild's swap locks) and fenced, so the drain
    after the cutoff claims what it queued, on this pass."""
    from scripts.recompute_property_stats import _ENQUEUE_PUBLISHED_SQL, run_incremental_pass

    conn = _FakeConn(script=_PASS_SCRIPT)
    run_incremental_pass(conn, batch_size=500)
    sqls = _sqls(conn)
    at = sqls.index(" ".join(_ENQUEUE_PUBLISHED_SQL.split()))
    assert sqls[at - 2:at] == ["SET LOCAL statement_timeout = '10min'", "SET LOCAL lock_timeout = '5s'"]
    assert "FOR UPDATE" in sqls[at + 1], "the enqueue's commit is fenced"
    claim = next(i for i, s in enumerate(sqls) if "FROM dirty_properties" in s)
    assert at < sqls.index("SELECT now()") < claim


def test_the_published_enqueue_is_browse_projections_where_less_browse_list():
    """The served rule and the publication rule rendered from their one definitions, as browse_projection
    carries them; bounded on the first-seen index to what the cap published within two hours."""
    import scripts.recompute_property_stats as rps
    from location_data.claims_common import served_location_predicate
    from toolkit.publication import CAP_SQL, published_predicate

    flat = " ".join(rps._ENQUEUE_PUBLISHED_SQL.split())
    assert flat.startswith("INSERT INTO dirty_properties (property_id) SELECT p.id FROM properties p WHERE ")
    assert f"p.first_seen_at > now() - {CAP_SQL} - interval '2 hours'" in flat
    for clause in ("p.status = 'active'", served_location_predicate("p.location_listing_ref_id"),
                   published_predicate("p"), "NOT EXISTS (SELECT 1 FROM browse_list b WHERE b.property_id = p.id)"):
        assert f"AND {clause}" in flat, clause
    assert flat.endswith("ON CONFLICT (property_id) DO NOTHING")


def test_a_failed_published_enqueue_is_logged_and_the_pass_still_drains(caplog: Any) -> None:
    import psycopg

    from scripts.recompute_property_stats import run_incremental_pass

    class _EnqueueFails(_FakeConn):
        def cursor(self):
            cur = super().cursor()
            orig = cur.execute

            def execute(sql, params=None):
                if sql.lstrip().startswith("INSERT INTO dirty_properties"):
                    raise psycopg.errors.LockNotAvailable("lock timeout")
                return orig(sql, params)

            cur.execute = execute  # type: ignore[method-assign]
            return cur

    conn = _EnqueueFails(script=_PASS_SCRIPT)
    with caplog.at_level("WARNING", logger="recompute_property_stats"):
        stats = run_incremental_pass(conn, batch_size=500)
    assert stats == {"skipped": False, "attached": 2, "recomputed": 0, "settled": 0}
    assert "MAINTENANCE published enqueue failed" in caplog.text and "lock timeout" in caplog.text
    assert _find(conn, "FROM dirty_properties") and _find(conn, _RELEASE)


_SETTLED = (lambda s: s.startswith("WITH settled AS"), [(41,), (42,)])


def rps_scope_sql() -> str:
    import scripts.recompute_property_stats as rps

    return rps._ENGINE_SCOPE_SQL


def test_the_pass_settles_last_and_brings_each_stamped_property_into_browse_at_once():
    """After the drain: the lease renewed first, then the stamp ALONE in its transaction under the
    drain's lock-wait ceiling, bound to the engine's own generation and hold reason (it row-locks
    what it stamps, and the engine's merges wait 5 s at most), then the Browse patch alone
    (`sync_browse_list`: no recompute, no row lock) over exactly the stamped ids."""
    from autodedup.incremental import EVIDENCE_HOLD_REASON, GENERATION
    from scripts.recompute_property_stats import (_RECOMPUTE_SCOPED_SQL, _SETTLE_SQL,
                                                  run_incremental_pass)

    conn = _FakeConn(script=[*_PASS_SCRIPT, _SETTLED])
    stats = run_incremental_pass(conn, batch_size=500)
    assert stats == {"skipped": False, "attached": 2, "recomputed": 0, "settled": 2}
    sqls = _sqls(conn)
    at = sqls.index(" ".join(_SETTLE_SQL.split()))
    assert max(i for i, s in enumerate(sqls) if "FROM dirty_properties" in s) < at
    assert sqls[at - 3].startswith(_RENEWAL)
    assert sqls[at - 2:at] == ["SET LOCAL statement_timeout = '10min'",
                               "SET LOCAL lock_timeout = '5s'"]
    assert conn.executed[at][1] == {"generation": GENERATION, "held": EVIDENCE_HOLD_REASON,
                                    "all_scope": False, "obec": [], "cast_obce": [], "okres": []}
    assert sqls.index(rps_scope_sql()) < at - 3, "the engine's scope is read before the stamp's transaction"
    assert "FOR UPDATE" in sqls[at + 1], "the stamp's commit is fenced"
    assert conn.executed[at + 2] == ("DELETE FROM browse_list WHERE property_id = ANY(%s)", ([41, 42],))
    assert "INSERT INTO browse_list" in sqls[at + 3]
    assert not any(" ".join(_RECOMPUTE_SCOPED_SQL.split()) == q for q in sqls[at:])


def test_a_failed_settle_is_logged_and_the_pass_still_returns(caplog: Any) -> None:
    import psycopg

    from scripts.recompute_property_stats import run_incremental_pass

    class _SettleFails(_FakeConn):
        def cursor(self):
            cur = super().cursor()
            orig = cur.execute

            def execute(sql, params=None):
                if sql.lstrip().startswith("WITH settled AS"):
                    raise psycopg.errors.LockNotAvailable("lock timeout")
                return orig(sql, params)

            cur.execute = execute  # type: ignore[method-assign]
            return cur

    conn = _SettleFails(script=_PASS_SCRIPT)
    with caplog.at_level("WARNING", logger="recompute_property_stats"):
        stats = run_incremental_pass(conn, batch_size=500)
    assert stats == {"skipped": False, "attached": 2, "recomputed": 0, "settled": 0}
    assert "MAINTENANCE settle failed" in caplog.text and "lock timeout" in caplog.text
    assert _find(conn, _RELEASE)


def test_the_settle_statement_reads_the_engine_and_locks_only_what_it_stamps():
    """Every unstamped property is a candidate (no LIMIT, no age floor: one waiting for the engine
    has no clock); ONE query judges and locks, so the row lock lands only on the rows it stamps;
    the engine's tables are read, never locked, and its generation, hold reason and scope are
    bound, never spelled."""
    import scripts.recompute_property_stats as rps
    from toolkit.publication import CAP_SQL

    flat = " ".join(rps._SETTLE_SQL.split())
    # A property with no ad is never stamped (a tip's, migration 783): nothing to serve.
    assert ("WHERE p.settled_at IS NULL AND (EXISTS (SELECT 1 FROM listings l WHERE l.property_id = p.id) "
            "OR NOT EXISTS (SELECT 1 FROM property_tips t WHERE t.property_id = p.id)) "
            "AND NOT EXISTS") in flat and "LIMIT" not in flat
    assert "p.status" not in flat and "first_seen_at >=" not in flat
    assert (f"AND ((p.first_seen_at <= now() - {CAP_SQL} AND NOT EXISTS (SELECT 1 FROM listings l JOIN autodedup.rt_fp f "
            f"ON f.generation = %(generation)s AND f.listing_id = l.id WHERE l.property_id = p.id "
            f"AND f.first_decided_at > now() - {CAP_SQL})) OR (") in flat, "the cap is one arm, counted from the read too"
    assert all(f"%({k})s" in flat for k in ("all_scope", "obec", "cast_obce", "okres"))
    assert flat.count("FOR ") == 1 and "FOR NO KEY UPDATE OF p SKIP LOCKED" in flat
    assert flat.index("autodedup.cluster_members") < flat.index("FOR NO KEY UPDATE"), "judge first, lock last"
    assert flat.count("WITH ") == 1 and "cand" not in flat
    assert all(t in flat for t in ("autodedup.rt_fp", "autodedup.pairs",
                                   "autodedup.cluster_members"))
    assert "'rt'" not in flat and "evidence_pending" not in flat
    assert flat.endswith("WHERE p.id = s.id AND p.settled_at IS NULL RETURNING p.id")


# --- lease heartbeat + bounded wait (the 2026-08-06 strand incident) ----------


def _hold() -> job_lease.Hold:
    return job_lease.Hold("property_maintenance", "full:x", 900, float("inf"))


def _renewals(conn: _FakeConn) -> list[str]:
    return [s for s in _sqls(conn) if s.startswith(_RENEWAL)]


def test_drain_dirty_renews_lease_once_per_slice():
    """A long drain (post-freeze backlog, nine-portal enqueue) must heartbeat
    its 15-min lease per claimed slice instead of silently outliving it."""
    conn = _DrainConn([[(7, "t1"), (8, "t1")], [(9, "t2")], []])
    total = _drain_dirty(conn, batch_size=2, cutoff="C", hold=_hold())
    assert total == 3
    # one renewal per claim attempt (two full slices + the terminating empty one)
    assert len(_renewals(conn)) == 3
    # ...and each slice's commit is fenced before its rows are dequeued
    sqls = _sqls(conn)
    fences = [i for i, q in enumerate(sqls) if "FOR UPDATE" in q and "scheduled_jobs" in q]
    dequeues = [i for i, q in enumerate(sqls) if q.startswith("DELETE FROM dirty_properties")]
    assert len(fences) == len(dequeues) == 2
    assert all(f < d for f, d in zip(fences, dequeues, strict=True))


def test_renew_lease_raises_when_lost():
    """A refused renewal = the TTL expired mid-work and another writer may hold
    the lease — continuing would recompute concurrently, so it must abort."""
    from scripts.recompute_property_stats import _renew_lease

    conn = _FakeConn()
    conn.lease_rows = []
    with pytest.raises(job_lease.LeaseLost, match="lease lost"):
        _renew_lease(conn, _hold())


def test_lease_ttl_is_short_everywhere():
    """The 3h full-sweep grant is what turned every timeout kill into a
    multi-hour maintenance freeze — a strand must now cost minutes. If this
    needs raising, renew more often instead."""
    import scripts.recompute_property_stats as rps

    assert rps._LEASE_TTL_S == 15 * 60
    assert not hasattr(rps, "_FULL_SWEEP_LEASE")


# --- full-sweep budget clean-stop --------------------------------------------


class _SweepConn(_FakeConn):
    """Context-manager conn driving main()'s full sweep without stubbing the
    batch loop: serves now(), max(id), and the saved resume cursor (next_lo,
    runs, cycle_started_at, young) when given one; the lease is granted."""

    def __init__(self, max_id: int, cursor: tuple[Any, ...] | None = None) -> None:
        super().__init__([
            (lambda s: s == "SELECT now()", [("CUTOFF",)]),
            (lambda s: "coalesce(max(id), 0) FROM properties" in s, [(max_id,)]),
            (lambda s: s.startswith("SELECT") and "property_sweep_cursor" in s,
             [cursor] if cursor else []),
        ])

    def __enter__(self) -> "_SweepConn":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False


def _run_sweep(monkeypatch: Any, conn: _SweepConn, argv: list[str],
               clock: list[float] | None = None,
               then: list[Any] | None = None) -> int:
    import sys

    import scripts.recompute_property_stats as rps

    monkeypatch.setenv("SUPABASE_DB_URL", "postgres://test")
    monkeypatch.setattr(sys, "argv", ["recompute_property_stats", *argv])
    # See _run_main: the sweep opens its connection via scraper.db.connect now.
    # `then` makes db.connect a QUEUE rather than a constant, so reconnect()
    # hands back a genuinely DIFFERENT connection (the same-object stub could
    # never prove the rebind).
    queue = [conn, *(then or [])]
    monkeypatch.setattr(rps.db, "connect",
                        lambda *a, **k: queue.pop(0) if len(queue) > 1 else queue[0])
    monkeypatch.setattr(rps.signal, "signal", lambda *a: None)
    if clock is not None:
        ticks = iter(clock)
        monkeypatch.setattr(rps.time, "monotonic", lambda: next(ticks))
    return rps.main()


def _stamps(conn: _FakeConn) -> list[Any]:
    """The (name, rows, duration_ms) of each derived_artifacts stamp the run sent, in order."""
    return [p for s, p in conn.executed if s == STAMP_DERIVED_ARTIFACT_SQL]


def test_full_sweep_renews_lease_every_batch(monkeypatch: Any) -> None:
    conn = _SweepConn(max_id=4000)  # 2 batches at the default size
    assert _run_sweep(monkeypatch, conn, []) == 0
    assert len([s for s in _sqls(conn) if s.startswith(_TAKE)]) == 1
    # one renewal before the first attach + one per batch + one before each batch's straggler
    # attach + three for each batch's drain (its step, its settle, then its one empty claim) + one
    # each before the reconcile and the finalize
    assert len(_renewals(conn)) == 1 + 2 + 2 + 3 * 2 + 1 + 1
    # complete walk → the swept-range clear over its whole range
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 1, "hi": 4001}]
    # ...and the property_sweep artifact stamp the jobs check reads (O(1) liveness signal),
    # never the retired app_settings row
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]
    assert not _find(conn, "property_sweep_last_complete")
    # every recompute statement runs under the raised per-statement ceiling
    # (the pooler's ~2-min default killed the first post-#971 batch at 3.5min), and the broker
    # book after it, in the same batch transaction, under its own (the lease-renew invariant)
    import scripts.recompute_property_stats as rps

    one = (f"SET LOCAL statement_timeout = '{rps._BATCH_STATEMENT_TIMEOUT}'", "WITH batch AS",
           f"SET LOCAL statement_timeout = '{rps._BOOK_STATEMENT_TIMEOUT}'", "WITH spells AS")
    # (each batch's drain then opens its stamp and its enqueue under the batch ceiling too)
    assert [next(p for p in one if s.startswith(p)) for s in _sqls(conn)
            if s.startswith(one)] == [*one, one[0], one[0]] * 2
    assert [p for s, p in conn.executed if s.startswith("WITH spells AS")] == [
        {"lo": 1, "hi": 2001}, {"lo": 2001, "hi": 4001}]
    # ...and keeps the session's lock wait: only the per-batch drain's statements bound their own
    sqls = _sqls(conn)
    bounded = [sqls[i + 1] for i, s in enumerate(sqls) if "lock_timeout" in s]
    assert bounded == [" ".join(rps._SETTLE_SQL.split()),
                       " ".join(rps._ENQUEUE_PUBLISHED_SQL.split())] * 2


def test_the_full_sweep_patches_no_browse_row(monkeypatch: Any) -> None:
    """It recomputes every property, and the hourly wholesale rebuild is already that job's
    read-model half: its batches touch no Browse row. Only the lane's own steps do, which it runs
    between batches because it holds their lease: births (the attach), the stamp that publishes
    (`_settle_fresh`: with no clock publishing, a sweep that did not stamp would hold every new
    property back for its whole run), and the published enqueue feeding the dirty drain
    (`_drain_published`)."""
    import scripts.recompute_property_stats as rps

    conn = _SweepConn(max_id=4000)
    assert _run_sweep(monkeypatch, conn, []) == 0
    enqueue = " ".join(rps._ENQUEUE_PUBLISHED_SQL.split())
    settle = " ".join(rps._SETTLE_SQL.split())
    assert {s for s in _sqls(conn) if "browse_list" in s or "settled_at" in s} == {enqueue, settle}


def test_the_full_sweep_births_stragglers_and_drains_after_every_batch(monkeypatch: Any, caplog: Any) -> None:
    """The sweep holds the maintenance lease for its whole run (20 min on 2XL, its whole 6,000 s budget
    on Large) and the worker's lane skips meanwhile, so an ad written during it waited for its property
    until the sweep let go (10 min median, 16 max, measured 2026-10-20), and with the rebuild hourly a cap
    release or a queued change would wait for its end too (#2505). Each batch is now followed by one
    attach and one published enqueue plus drain on the lease the sweep already holds, each step renewed
    first; the run's births and drained properties are counted in its log."""
    import scripts.recompute_property_stats as rps

    def attach(c: Any, **_: Any) -> int:
        c.executed.append(("ATTACH", None))
        return 1

    def drain(c: Any, batch_size: int, hold: Any) -> int:
        assert batch_size == 2000 and hold is not None
        c.executed.append(("DRAIN", None))
        return 2

    monkeypatch.setattr(rps, "_attach_stragglers", attach)
    monkeypatch.setattr(rps, "_drain_published", drain)
    conn = _SweepConn(max_id=6000)  # 3 batches at the default size
    with caplog.at_level("INFO", logger="recompute_property_stats"):
        assert _run_sweep(monkeypatch, conn, []) == 0

    def kind(s: str) -> str | None:
        if s.startswith((_TAKE, _RENEWAL)):
            return "lease"
        if "WITH batch AS" in s:
            return "batch"
        return {"ATTACH": "attach", "DRAIN": "drain"}.get(s)

    steps = [k for k in (kind(s) for s in _sqls(conn)) if k]
    assert steps == ["lease", "lease", "attach",
                     "lease", "batch", "lease", "attach", "lease", "drain",
                     "lease", "batch", "lease", "attach", "lease", "drain",
                     "lease", "batch", "lease", "attach", "lease", "drain",
                     "lease", "lease"]
    assert "attached=4 drained=6 " in caplog.text


def test_the_sweeps_drain_is_the_passes_queue_then_cutoff_then_drain() -> None:
    """`_drain_published` is the incremental pass's Browse half in its order: the enqueue commits
    before the cutoff is read, so the drain claims what it queued."""
    from scripts.recompute_property_stats import _ENQUEUE_PUBLISHED_SQL, _drain_published

    conn = _DrainConn([[(7, "t1")], []])
    assert _drain_published(conn, batch_size=500, hold=_hold()) == 1
    sqls = _sqls(conn)
    at = sqls.index(" ".join(_ENQUEUE_PUBLISHED_SQL.split()))
    claims = [i for i, s in enumerate(sqls) if s.startswith("SELECT property_id, marked_at FROM dirty_properties")]
    assert at < sqls.index("SELECT now()") < claims[0] and len(claims) == 2
    assert {conn.executed[i][1]["cutoff"] for i in claims} == {"CUTOFF"}
    assert conn.recomputed == [[7]]


def test_a_failed_drain_never_stops_the_backstop_sweep(monkeypatch: Any, caplog: Any) -> None:
    """Like a failed birth: the lane drains once the lease is free, so the sweep logs it and goes on to
    finish and stamp its cycle; a lost lease still stops it."""
    import scripts.recompute_property_stats as rps

    calls = {"n": 0}

    def drain(c: Any, batch_size: int, hold: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("deadlock detected")
        return 0

    monkeypatch.setattr(rps, "_drain_published", drain)
    conn = _SweepConn(max_id=6000)  # 3 batches at the default size
    with caplog.at_level("WARNING", logger="recompute_property_stats"):
        assert _run_sweep(monkeypatch, conn, []) == 0
    assert len([s for s in _sqls(conn) if "WITH batch AS" in s]) == 3
    assert calls["n"] == 3
    assert "RECOMPUTE sweep.drain failed after batch=2001-4001: deadlock detected" in caplog.text
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]

    def lost(c: Any, batch_size: int, hold: Any) -> int:
        raise job_lease.LeaseLost("lease lost")

    monkeypatch.setattr(rps, "_drain_published", lost)
    with pytest.raises(job_lease.LeaseLost):
        _run_sweep(monkeypatch, _SweepConn(max_id=6000), [])


def test_a_failed_birth_never_stops_the_backstop_sweep(monkeypatch: Any, caplog: Any) -> None:
    """A per-batch attach that fails (a lock or deadlock against the broker lane, say) only
    delays births the worker's lane makes once the lease is free; the sweep logs it and goes on
    to finish and stamp its cycle instead of dying mid-cycle without a cursor."""
    import scripts.recompute_property_stats as rps

    calls = {"n": 0}

    def attach(c: Any, **_: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("deadlock detected")
        return 0

    monkeypatch.setattr(rps, "_attach_stragglers", attach)
    conn = _SweepConn(max_id=6000)  # 3 batches at the default size
    with caplog.at_level("WARNING", logger="recompute_property_stats"):
        assert _run_sweep(monkeypatch, conn, []) == 0

    assert len([s for s in _sqls(conn) if "WITH batch AS" in s]) == 3
    assert calls["n"] == 4
    assert "RECOMPUTE sweep.attach failed after batch=1-2001: deadlock detected" in caplog.text
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]


def test_a_lost_lease_during_a_birth_still_stops_the_sweep(monkeypatch: Any) -> None:
    import scripts.recompute_property_stats as rps

    calls = {"n": 0}

    def attach(c: Any, **_: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            raise job_lease.LeaseLost("maintenance lease lost mid-work")
        return 0

    monkeypatch.setattr(rps, "_attach_stragglers", attach)
    conn = _SweepConn(max_id=6000)
    with pytest.raises(job_lease.LeaseLost):
        _run_sweep(monkeypatch, conn, [])
    assert len([s for s in _sqls(conn) if "WITH batch AS" in s]) == 1
    assert _stamps(conn) == []


class _CommitMarkingSweepConn(_SweepConn):
    def transaction(self) -> Any:
        return _TxnMarkingConn.transaction(self)


def test_every_write_transaction_of_the_sweep_ends_with_the_fence(monkeypatch: Any) -> None:
    """A lease that lapses mid-batch must not commit beside the next holder: the commit fence is
    each write transaction's LAST statement, so its row lock lasts until that commit."""
    conn = _CommitMarkingSweepConn(max_id=4000)
    assert _run_sweep(monkeypatch, conn, []) == 0
    txn: list[str] = []
    writes = 0
    for sql in _sqls(conn):
        if sql == "BEGIN":
            txn = []
        elif sql == "COMMIT":
            if any(w in q for q in txn for w in ("WITH batch AS", "DELETE FROM dirty_properties",
                                                 "UPDATE properties p SET")):
                writes += 1
                assert "FOR UPDATE" in txn[-1] and "scheduled_jobs" in txn[-1], txn[-1]
        else:
            txn.append(sql)
    assert writes == 6, "two batches, each one's stamp, the reconcile and the finalize"


def test_a_refused_fence_stops_the_sweep_before_it_stamps(monkeypatch: Any) -> None:
    import scripts.recompute_property_stats as rps

    def refuse(c: Any, hold: Any) -> None:
        raise job_lease.LeaseLost("lapsed")

    monkeypatch.setattr(rps.job_lease, "fence", refuse)
    conn = _SweepConn(max_id=6000)
    with pytest.raises(job_lease.LeaseLost):
        _run_sweep(monkeypatch, conn, [])
    assert len([s for s in _sqls(conn) if "WITH batch AS" in s]) == 1
    assert _stamps(conn) == []
    assert _find(conn, "SET lease_holder = NULL"), "the lane's release still runs"


def test_a_sweep_that_cannot_take_the_lease_is_red_and_releases_nothing(monkeypatch: Any) -> None:
    import scripts.recompute_property_stats as rps

    monkeypatch.setattr(rps, "_MAX_LEASE_WAIT_SECONDS", 0.0)
    monkeypatch.setattr(rps.job_lease.time, "sleep", lambda s: None)
    conn = _SweepConn(max_id=2000)
    conn.lease_rows = []
    with pytest.raises(RuntimeError, match="failing RED"):
        _run_sweep(monkeypatch, conn, [])
    assert not [s for s in _sqls(conn) if "WITH batch AS" in s]
    assert not _find(conn, _RELEASE)


# monotonic: started_at, batch-1 deadline check, batch-1 per-batch timing, batch-2 deadline
# check (over a 60s budget), then the elapsed stamps in logging.
_BUDGET_STOP_CLOCK = [0.0, 5.0, 50.0, 100.0, 101.0, 102.0, 103.0]
_CURSOR_SAVE = "VALUES ('property_sweep_cursor'"
_CURSOR_DROP = "DELETE FROM app_settings WHERE key = 'property_sweep_cursor'"
_CURSOR_READ = "SELECT (value->>'next_lo')"


def _swept(conn: _FakeConn) -> list[tuple[int, int]]:
    return [(p["lo"], p["hi"]) for s, p in conn.executed if "WITH batch AS" in s]


# Pinned as text, not read from the module: psycopg ignores unused mapping keys, so a dropped
# bound would still be handed its parameter and pass every params-only assertion.
_SCOPED_CLEAR = ("DELETE FROM dirty_properties WHERE marked_at <= %(cutoff)s "
                 "AND property_id >= %(lo)s AND property_id < %(hi)s")


def _dirty_clears(conn: _FakeConn) -> list[Any]:
    clears = [(s, p) for s, p in conn.executed if s.startswith("DELETE FROM dirty_properties")]
    assert all(s == _SCOPED_CLEAR for s, _ in clears), "every sweep clear is bounded both ways"
    return [p for _, p in clears]


def test_a_fresh_cycle_stopped_by_the_budget_saves_its_cursor_and_exits_green(
    monkeypatch: Any, caplog: Any,
) -> None:
    """The first budget stop of a cycle is tolerated: exit 0 with a warning naming where the
    next run resumes, and save that cursor. It still clears dirty rows ONLY in the range it
    swept (a wider clear would erase the recompute signal for unswept ids, leaving them stale
    until the next cycle instead of healed by the next incremental pass), and stamps nothing:
    a stale stamp IS the health check's alarm condition."""
    conn = _SweepConn(max_id=6000)  # 3 batches at the default size
    rc = _run_sweep(monkeypatch, conn, ["--max-seconds", "60"], clock=list(_BUDGET_STOP_CLOCK))
    assert rc == 0
    assert "the next run resumes this cycle at id 2001" in caplog.text
    assert _swept(conn) == [(1, 2001)]
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 1, "hi": 2001}]
    saved = _find(conn, _CURSOR_SAVE)
    assert saved and saved[1] == {"next_lo": 2001, "cycle_started_at": "CUTOFF", "runs": 1}
    assert not _find(conn, "NOT EXISTS (SELECT 1 FROM listings l WHERE l.property_id = p.id)")
    assert _stamps(conn) == []
    assert _find(conn, _RELEASE)


class _TxnSweepConn(_SweepConn):
    transaction = _TxnMarkingConn.transaction


def test_a_resumed_run_finishes_the_cycle_from_its_cursor(monkeypatch: Any) -> None:
    """Run 2 walks [next_lo, max_id] only and clears only that range's dirt (ids below it were
    recomputed by run 1 and may be dirty again), reconciles, stamps the property_sweep artifact
    with what THIS run recomputed and how long it ran, and deletes the cursor in the stamp's
    own transaction."""
    conn = _TxnSweepConn(max_id=6000, cursor=(2001, 1, "CYCLE", True))
    conn.script.append((lambda s: "WITH batch AS" in s, [(None,)] * 7))  # 7 written a batch
    # monotonic: started_at, then 5 s for every later read, so the run's elapsed is 5 s
    assert _run_sweep(monkeypatch, conn, [], clock=[0.0] + [5.0] * 63) == 0
    assert _swept(conn) == [(2001, 4001), (4001, 6001)]
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 2001, "hi": 6001}]
    assert _find(conn, "NOT EXISTS (SELECT 1 FROM listings l WHERE l.property_id = p.id)")
    assert _stamps(conn) == [("property_sweep", 2 * 7, 5000)]
    assert not _find(conn, _CURSOR_SAVE)
    order = _sqls(conn)
    clear = next(i for i, s in enumerate(order) if s.startswith("DELETE FROM dirty_properties"))
    stamped = order.index(STAMP_DERIVED_ARTIFACT_SQL)
    dropped = order.index(_CURSOR_DROP)
    begin = max(i for i in range(clear) if order[i] == "BEGIN")
    assert begin < clear < stamped < dropped < order.index("COMMIT", begin)
    assert _find(conn, _RELEASE)


def test_a_resumed_run_stopped_by_the_budget_again_is_red_and_advances_the_cursor(
    monkeypatch: Any, caplog: Any,
) -> None:
    """A cycle that needs three or more runs is genuinely too slow: RED, with the cycle facts
    in the message, and the cursor still advanced so a run within the age limit continues."""
    conn = _SweepConn(max_id=6000, cursor=(2001, 1, "CYCLE", True))
    rc = _run_sweep(monkeypatch, conn, ["--max-seconds", "60"], clock=list(_BUDGET_STOP_CLOCK))
    assert rc == 1
    assert "three or more runs" in caplog.text and "investigate per-batch cost" in caplog.text
    assert _swept(conn) == [(2001, 4001)]
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 2001, "hi": 4001}]
    saved = _find(conn, _CURSOR_SAVE)
    assert saved and saved[1] == {"next_lo": 4001, "cycle_started_at": "CYCLE", "runs": 2}
    assert not _find(conn, "NOT EXISTS (SELECT 1 FROM listings l WHERE l.property_id = p.id)")
    assert _stamps(conn) == []
    assert _find(conn, _RELEASE)


@pytest.mark.parametrize("cursor", [
    (2001, 1, "OLD", False),     # the cycle began more than _CURSOR_MAX_AGE ago
    (8001, 1, "CYCLE", True),    # past max_id
    (1, 1, "CYCLE", True),       # nothing to skip
], ids=["stale", "past-max-id", "at-id-1"])
def test_a_cursor_that_cannot_continue_its_cycle_is_ignored(
    monkeypatch: Any, caplog: Any, cursor: tuple[Any, ...],
) -> None:
    """A stale cursor would let the stamp vouch for a reconcile whose lower half is days old:
    walk from id 1 as a fresh cycle instead. The age is judged by the database's clock."""
    import scripts.recompute_property_stats as rps

    conn = _SweepConn(max_id=6000, cursor=cursor)
    assert _run_sweep(monkeypatch, conn, []) == 0
    read = _find(conn, _CURSOR_READ)
    assert read and read[1] == {"max_age": rps._CURSOR_MAX_AGE}
    assert "ignoring the saved cursor" in caplog.text
    assert _swept(conn) == [(1, 2001), (2001, 4001), (4001, 6001)]
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]
    assert _find(conn, _CURSOR_DROP)


def test_a_fresh_complete_walk_clears_its_whole_range_and_leaves_no_cursor(
    monkeypatch: Any,
) -> None:
    """No cursor: walk from id 1 as before. The one dirty clear covers [1, max_id + 1), which
    stands in for the deleted global `_CLEAR_DIRTY_SQL` (why that is the same clear: the comment
    on `_CLEAR_DIRTY_SWEPT_SQL`)."""
    import scripts.recompute_property_stats as rps

    conn = _SweepConn(max_id=4000)
    assert _run_sweep(monkeypatch, conn, []) == 0
    assert _swept(conn) == [(1, 2001), (2001, 4001)]
    assert not hasattr(rps, "_CLEAR_DIRTY_SQL")
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 1, "hi": 4001}]
    assert _find(conn, "NOT EXISTS (SELECT 1 FROM listings l WHERE l.property_id = p.id)")
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]
    assert _find(conn, _CURSOR_DROP) and not _find(conn, _CURSOR_SAVE)


def test_the_stamp_is_visible_to_the_stamping_rail() -> None:
    """tests/test_derived_artifacts_stamping.py (the advisory migrations lane) reads only a call whose first
    argument is spelled `conn` and whose name is a literal: renaming `_finalize`'s parameter would hide this
    producer from it, and property_sweep would read as stamped by nothing."""
    from tests.test_derived_artifacts_stamping import _PY_CALL

    src = (Path(__file__).resolve().parents[1] / "scripts" / "recompute_property_stats.py").read_text(
        encoding="utf-8")
    assert [m["arg"].strip() for m in _PY_CALL.finditer(src)] == ['"property_sweep"']


def test_the_cursor_survives_one_daily_gap_but_not_two() -> None:
    """The daily cron starts hours late and unevenly, so the next day's run must still find the
    cycle young enough to resume; the day after must start over at id 1."""
    import scripts.recompute_property_stats as rps

    assert 24 * 3600 < _interval_seconds(rps._CURSOR_MAX_AGE) < 48 * 3600


def test_the_dry_run_reports_the_cursor_and_writes_nothing(
    monkeypatch: Any, caplog: Any,
) -> None:
    import logging

    caplog.set_level(logging.INFO)
    conn = _SweepConn(max_id=6000, cursor=(2001, 1, "CYCLE", True))
    conn.script.append((lambda s: s.startswith("SELECT count(*)"), [(7,)]))
    assert _run_sweep(monkeypatch, conn, ["--dry-run"]) == 0
    assert "(2001, 1, 'CYCLE', True)" in caplog.text
    assert not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s in _sqls(conn))
    assert not _find(conn, "scheduled_jobs")


def test_a_fresh_run_stopped_before_its_first_batch_is_red_and_saves_nothing(
    monkeypatch: Any, caplog: Any,
) -> None:
    """The budget clock starts before the lease wait and the straggler attach, so a backlog can
    spend it before batch 1. A cursor at id 1 is never resumed, so there is no cycle to continue:
    RED and nothing saved, or every such day would exit green."""
    conn = _SweepConn(max_id=6000)
    # monotonic: started_at, batch-1 deadline check (past 60s), elapsed
    rc = _run_sweep(monkeypatch, conn, ["--max-seconds", "60"], clock=[0.0, 100.0, 101.0])
    assert rc == 1
    assert "before the first batch" in caplog.text and "resumes" not in caplog.text
    assert _swept(conn) == [] and _dirty_clears(conn) == []
    assert not _find(conn, _CURSOR_SAVE) and _stamps(conn) == []
    assert _find(conn, _RELEASE)


def test_a_cursor_at_the_last_id_still_resumes(monkeypatch: Any) -> None:
    """`next_lo <= max_id`: a stop on the batch holding only the last id continues the cycle."""
    conn = _SweepConn(max_id=6001, cursor=(6001, 1, "CYCLE", True))
    assert _run_sweep(monkeypatch, conn, []) == 0
    assert _swept(conn) == [(6001, 8001)]
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]


def test_an_unreadable_cursor_costs_one_fresh_cycle_not_every_run(
    monkeypatch: Any, caplog: Any,
) -> None:
    """The Settings page edits any app_settings row as raw JSON, and the read casts in SQL. A
    value the casts reject is a DataError, which run_resilient never retries: it must start a
    fresh cycle (whose completion deletes the row), not red every run until fixed by hand."""
    import psycopg

    class _HandEditedCur(_Cur):
        def execute(self, sql: str, params: Any = None) -> None:
            if "value->>'next_lo'" in sql:
                raise psycopg.errors.InvalidTextRepresentation(
                    'invalid input syntax for type bigint: "540k"')
            super().execute(sql, params)

    class _HandEditedConn(_SweepConn):
        def cursor(self) -> Any:
            return _HandEditedCur(self)

    conn = _HandEditedConn(max_id=4000)
    assert _run_sweep(monkeypatch, conn, []) == 0
    assert "unreadable" in caplog.text and "540k" in caplog.text
    assert _swept(conn) == [(1, 2001), (2001, 4001)]
    assert _find(conn, _CURSOR_DROP)


def test_the_cursor_sql_reads_back_what_it_saves() -> None:
    """The fakes serve canned rows, not SQL, so pin the SQL's own half of the contract: the read
    names the keys the save writes, in `_resume_point`'s order; a cursor is young while its
    cycle began after now() - max_age; and the save is an upsert (a resumed run that stops
    again saves over the cursor)."""
    import re

    import scripts.recompute_property_stats as rps

    def built(sql: str) -> dict[str, str]:
        return dict(re.findall(r"'(\w+)', %\((\w+)\)s", sql))

    read = " ".join(rps._READ_SWEEP_CURSOR_SQL.split())
    assert re.findall(r"value->>'(\w+)'", read) == [
        "next_lo", "runs", "cycle_started_at", "cycle_started_at"]
    assert "(value->>'cycle_started_at')::timestamptz > now() - %(max_age)s::interval" in read
    assert built(rps._SAVE_SWEEP_CURSOR_SQL) == {
        "next_lo": "next_lo", "cycle_started_at": "cycle_started_at", "runs": "runs"}
    assert "ON CONFLICT (key) DO UPDATE" in rps._SAVE_SWEEP_CURSOR_SQL


class _SettingsCur(_Cur):
    """app_settings as a dict: an upsert stores the jsonb object its SQL builds from its
    ('key', %(param)s) pairs, a DELETE pops the row, and the cursor read serves back the keys
    it names, young by the fake database's clock."""

    def execute(self, sql: str, params: Any = None) -> None:
        import re

        super().execute(sql, params)
        s, rows = self._conn.executed[-1][0], self._conn.settings
        key = re.search(r"'(property_sweep_\w+)'", s)
        if key is None:
            return
        if s.startswith("INSERT INTO app_settings"):
            rows[key[1]] = {k: params[p] for k, p in re.findall(r"'(\w+)', %\((\w+)\)s", s)}
        elif s.startswith("DELETE FROM app_settings"):
            rows.pop(key[1], None)
        elif s.startswith("SELECT") and key[1] in rows:
            *values, began = (rows[key[1]].get(k) for k in re.findall(r"value->>'(\w+)'", s))
            age = (self._conn.now - began).total_seconds()
            self._rows = [(*values, age < _interval_seconds(params["max_age"]))]


class _SettingsSweepConn(_SweepConn):
    def __init__(self, max_id: int, settings: dict[str, Any], now: Any) -> None:
        super().__init__(max_id)
        self.settings, self.now = settings, now
        self.script.insert(0, (lambda s: s == "SELECT now()", [(now,)]))  # first match wins

    def cursor(self) -> Any:
        return _SettingsCur(self)


@pytest.mark.parametrize("gap_hours, resumed", [(25, True), (37, False)])
def test_the_next_run_continues_from_exactly_what_the_last_one_saved(
    monkeypatch: Any, gap_hours: int, resumed: bool,
) -> None:
    """Run 1 stops on budget; run 2 reads back the row run 1 wrote and finishes the cycle, or
    starts over at id 1 once the cycle is past _CURSOR_MAX_AGE. Either way the run stamps the
    property_sweep artifact and the cursor is gone."""
    from datetime import UTC, datetime, timedelta

    settings: dict[str, Any] = {}
    start = datetime(2026, 10, 3, 10, tzinfo=UTC)
    first = _SettingsSweepConn(6000, settings, now=start)
    rc = _run_sweep(monkeypatch, first, ["--max-seconds", "60"], clock=list(_BUDGET_STOP_CLOCK))
    assert rc == 0
    assert settings == {
        "property_sweep_cursor": {"next_lo": 2001, "cycle_started_at": start, "runs": 1}}

    later = start + timedelta(hours=gap_hours)
    second = _SettingsSweepConn(6000, settings, now=later)
    assert _run_sweep(monkeypatch, second, [], clock=[0.0] * 32) == 0
    assert settings == {}
    assert _swept(second)[0] == ((2001, 4001) if resumed else (1, 2001))
    assert [s[0] for s in _stamps(second)] == ["property_sweep"]


class _DropAfterCur(_Cur):
    """Runs the statement, then loses the reply ONCE for the first one matching
    `conn.drop_after`: a drop that may follow the server's COMMIT."""

    def execute(self, sql: str, params: Any = None) -> None:
        import psycopg

        super().execute(sql, params)
        if self._conn.drop_after and self._conn.drop_after in self._conn.executed[-1][0]:
            self._conn.drop_after = None
            raise psycopg.OperationalError("server closed the connection unexpectedly")


class _DropAfterSweepConn(_SweepConn):
    def __init__(self, max_id: int, cursor: tuple[Any, ...], drop_after: str) -> None:
        super().__init__(max_id, cursor)
        self.drop_after: str | None = drop_after

    def cursor(self) -> Any:
        return _DropAfterCur(self)


@pytest.mark.parametrize("drop_after, budget_stop", [
    (_CURSOR_READ, False), (_CURSOR_SAVE, True), (_CURSOR_DROP, False),
], ids=["read", "stop", "finalize"])
def test_a_dropped_cursor_statement_replays_with_identical_values(
    monkeypatch: Any, drop_after: str, budget_stop: bool,
) -> None:
    """Every cursor read and write runs through step(), so a drop replays the whole op. Its
    values (next_lo, runs + 1, the cycle's start; the stamp's rows and duration) are fixed
    before the op, so a replay after a COMMIT the client never saw writes the same row again:
    never runs + 2."""
    import scripts.recompute_property_stats as rps

    monkeypatch.setattr(rps.db.time, "sleep", lambda s: None)
    conn = _DropAfterSweepConn(6000, cursor=(2001, 1, "CYCLE", True), drop_after=drop_after)
    argv, clock = (["--max-seconds", "60"], list(_BUDGET_STOP_CLOCK)) if budget_stop else ([], None)
    assert _run_sweep(monkeypatch, conn, argv, clock=clock) == (1 if budget_stop else 0)
    replays = 1 if drop_after == _CURSOR_READ else 2
    hi = 4001 if budget_stop else 6001
    assert _dirty_clears(conn) == [{"cutoff": "CUTOFF", "lo": 2001, "hi": hi}] * replays
    if budget_stop:
        assert [p for s, p in conn.executed if _CURSOR_SAVE in s] == [
            {"next_lo": 4001, "cycle_started_at": "CYCLE", "runs": 2}] * replays
    else:
        stamps = _stamps(conn)
        assert stamps == [stamps[0]] * replays and stamps[0][0] == "property_sweep"


class _FlakyCur(_Cur):
    """Fails the FIRST recompute statement with a transient drop, then behaves."""

    def execute(self, sql: str, params: Any = None) -> None:
        import psycopg

        s = " ".join(sql.split())
        if "WITH batch AS" in s and self._conn.fail_once:
            self._conn.fail_once = False
            raise psycopg.OperationalError("SSL connection has been closed unexpectedly")
        super().execute(sql, params)


class _FlakySweepConn(_SweepConn):
    def __init__(self, max_id: int) -> None:
        super().__init__(max_id)
        self.fail_once = True

    def cursor(self) -> Any:
        return _FlakyCur(self)


def test_batch_retry_renews_the_lease_on_every_attempt(monkeypatch: Any) -> None:
    """A retried batch can occupy 2 x _BATCH_STATEMENT_TIMEOUT (20 min), past
    the 15-min _LEASE_TTL_S. So the renewal must be the first statement of the
    RETRIED op — renewing once per loop iteration would let the replay outlive
    its own lease, handing maintenance to another writer mid-batch and reding
    the sweep on the next renewal."""
    import scripts.recompute_property_stats as rps

    monkeypatch.setattr(rps.db.time, "sleep", lambda s: None)
    conn = _FlakySweepConn(max_id=2000)  # exactly one batch
    assert _run_sweep(monkeypatch, conn, []) == 0
    order = _sqls(conn)
    grants = [i for i, s in enumerate(order) if s.startswith((_TAKE, _RENEWAL))]
    recomputes = [i for i, s in enumerate(order) if "WITH batch AS" in s]
    # acquisition + one before the first attach + one renewal per ATTEMPT (2), not per
    # loop iteration (1), then the batch's straggler attach, its drain (the step, its settle
    # and its one empty claim), the reconcile and the finalize renew once each
    assert len(grants) == 10
    # the failed attempt never recorded its statement; the replay did, and its
    # own renewal came first
    assert len(recomputes) == 1
    assert len([g for g in grants if g < recomputes[-1]]) == 4
    # the sweep still completed normally on the replay
    assert [s[0] for s in _stamps(conn)] == ["property_sweep"]


class _DroppingCur(_Cur):
    """Fails the FIRST recompute statement with a drop that KILLS the connection,
    so run_resilient takes its reconnect arm rather than replaying in place."""

    def execute(self, sql: str, params: Any = None) -> None:
        import psycopg

        s = " ".join(sql.split())
        if "WITH batch AS" in s and self._conn.fail_once:
            self._conn.fail_once = False
            self._conn.broken = True
            raise psycopg.OperationalError("SSL connection has been closed unexpectedly")
        super().execute(sql, params)


class _DroppingSweepConn(_SweepConn):
    def __init__(self, max_id: int, fail_once: bool = False) -> None:
        super().__init__(max_id)
        self.fail_once = fail_once
        self.broken = False
        self.closed = False

    def cursor(self) -> Any:
        if self.closed:
            raise psycopg.OperationalError("the connection is closed")
        return _DroppingCur(self)

    def transaction(self) -> Any:
        if self.closed:
            raise psycopg.OperationalError("the connection is closed")
        return super().transaction()

    def close(self) -> None:
        self.closed = True


def test_full_sweep_finishes_on_the_fresh_conn_after_a_pooler_drop(
    monkeypatch: Any,
) -> None:
    """`step`'s `nonlocal conn` rebind is what carries a reconnect through the
    REST of the sweep. Nothing exercised it: the existing flaky fake never sets
    `broken`, so run_resilient always took the same-connection arm. If the rebind
    ever regresses the symptom is silent — the finalize lands on a dead socket. The
    lease goes back too: its holding connection is the dead one, so the release
    opens a fresh connection of its own."""
    import scripts.recompute_property_stats as rps

    monkeypatch.setattr(rps.db.time, "sleep", lambda s: None)
    first = _DroppingSweepConn(max_id=4000, fail_once=True)  # 2 batches
    fresh = _DroppingSweepConn(max_id=4000)
    release = _DroppingSweepConn(max_id=4000)

    assert _run_sweep(monkeypatch, first, [], then=[fresh, release]) == 0

    # the dead original is closed by run_resilient and never written to again
    assert first.broken and first.closed
    assert _stamps(first) == []
    assert not _find(first, _RELEASE)
    # ...and the whole remaining sweep ran on the replacement: the replayed batch,
    # the SECOND batch (proving the rebind outlived one step()) and the completion stamp.
    recomputes = [p for s, p in fresh.executed if "WITH batch AS" in s]
    assert [(p["lo"], p["hi"]) for p in recomputes] == [(1, 2001), (2001, 4001)]
    assert [s[0] for s in _stamps(fresh)] == ["property_sweep"]
    assert _find(release, _RELEASE)


# --- connection / lease resilience + budget headroom --------------------------


def test_a_release_on_a_dead_connection_falls_back_to_the_callers_reconnect() -> None:
    """When run_resilient exhausts its budget on a DROPPED socket it closes both the
    original and its replacement, so no live handle survives for the release: it
    lands on the sweep's own `reconnect`, not on `held`'s one-attempt connection."""
    import scripts.recompute_property_stats as rps

    class _DyingConn(_FakeConn):
        dead = False

        def cursor(self) -> Any:
            if self.dead:
                raise psycopg.OperationalError("the connection is closed")
            return super().cursor()

    class _ClosableConn(_FakeConn):
        closed = False

        def close(self) -> None:
            self.closed = True

    conn, fresh = _DyingConn(), _ClosableConn()
    with rps._maintenance_lease(conn, "full", reconnect=lambda: fresh) as hold:
        assert hold is not None and hold.holder.startswith("full:")
        conn.dead = True
    assert _find(fresh, _RELEASE)
    # the release owns the connection it opened, so it must close it
    assert fresh.closed


def test_the_runner_timeout_covers_the_budget_ceiling() -> None:
    """`_MAX_BUDGET_SECONDS` and the `property_sweep` entry's `timeout_s`
    (scraper/jobs.py, #2027) are ONE decision: the clean-stop only beats the
    runner's kill while the timeout leaves room for the budget PLUS one
    in-flight batch (bounded by `_BATCH_STATEMENT_TIMEOUT`) plus
    prelude/finalize. Raising one alone re-creates the stopped run this script
    exists to eliminate."""
    import scripts.recompute_property_stats as rps
    from scraper import jobs

    [entry] = [j for j in jobs.runner_jobs() if j.name == "property_sweep"]
    timeout_s = entry.timeout_s
    # One in-flight batch = _BATCH_STATEMENT_TIMEOUT x its retry budget (the
    # deadline is only checked at a batch boundary, so a batch that starts just
    # under the wire runs its full retried worst case past it). DERIVED from the
    # constant, not the literal 10 it happens to hold: with the number hardcoded,
    # raising _BATCH_STATEMENT_TIMEOUT to 30min left this guard passing while the
    # real worst case (9720s) had already outgrown the 7800s backstop — a SIGKILL
    # mid-sweep, reported by GH as `cancelled`, emailing nobody.
    # A batch is two statements since migration 691: the rollup, then the broker book.
    batch_ceiling_s = (_interval_seconds(rps._BATCH_STATEMENT_TIMEOUT)
                       + _interval_seconds(rps._BOOK_STATEMENT_TIMEOUT))
    in_flight_batch_s = batch_ceiling_s * rps._BATCH_RESILIENT_ATTEMPTS
    assert timeout_s >= rps._MAX_BUDGET_SECONDS + in_flight_batch_s + 120
    # The module's other, previously unguarded invariant (see the comment above
    # _BATCH_STATEMENT_TIMEOUT): renewal fires as the first statement of each
    # batch ATTEMPT, so one batch's ceilings are the longest possible renewal
    # gap and must stay comfortably under the lease TTL.
    assert batch_ceiling_s < rps._LEASE_TTL_S - job_lease.FENCE_MARGIN_S

    # The entry's budget runs whole: at or under the clamp, never silently truncated to it.
    budget = float(entry.argv[entry.argv.index("--max-seconds") + 1])
    assert budget <= rps._MAX_BUDGET_SECONDS


# --- one property, one voice (migrations 561 + 588) --------------------------------------

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
MIGRATION_561 = MIGRATIONS / "561_one_property_view.sql"
MIGRATION_588 = MIGRATIONS / "588_canonical_order_and_portal_dates.sql"
ADVERT_FIELDS = (
    "repr_listing_id", "repr_listing_ref_id", "category_main", "category_type",
    "category_sub_cb", "disposition", "area_m2", "current_price_czk",
    "building_condition_level", "apartment_condition_level", "furnished", "source",
)
AMENITIES = ("has_lift", "has_balcony", "has_parking", "terrace", "garage", "cellar")
PHYSICAL_FACTS = (
    "usable_area", "estate_area", "garden_area", "parking_lots", "building_type", "ownership",
)


def _set_clause(sql: str) -> str:
    """The recompute UPDATE's SET list, up to its FROM."""
    return sql.split("UPDATE properties p SET", 1)[1].split("FROM child_agg", 1)[0]


def _rhs(set_clause: str, column: str) -> str:
    """The (single-line) expression assigned to `column`."""
    import re

    m = re.search(rf"^\s*{re.escape(column)}\s*=\s*(.+?),?$", set_clause, re.M)
    assert m, f"{column} is not assigned in the SET list"
    return m[1].strip().rstrip(",")


def _child_agg(sql: str) -> str:
    return " ".join(sql.split("child_agg AS (", 1)[1].split("\n    ),", 1)[0].split())


def test_the_one_order_is_spelled_once_in_the_function():
    """MS5: active first, then a map point, then the earliest first sighting among active
    adverts / the latest last sighting among inactive ones, then portal trust, then the id.
    The rollup reads the rank and orders nothing of its own."""
    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    body = " ".join(MIGRATION_588.read_text().split())
    assert ("order by l.is_active desc, (ll.geom is not null) desc, "
            "case when l.is_active then l.first_seen_at end, "
            "case when not l.is_active then l.last_seen_at end desc, "
            "public.source_trust_rank(l.source), l.id))::integer") in body
    sql = " ".join(_RECOMPUTE_BATCH_SQL.split())
    assert "CROSS JOIN LATERAL property_canonical_listings(b.id) o" in sql
    for gone in ("source_trust_rank", "src_rank", "DISTINCT ON", "best_area", "golden", "coalesce(c."):
        assert gone not in sql, f"a second ordering or fallback is back: {gone}"


def test_every_advert_field_comes_from_the_canonical_advert():
    """Price, area and category from one row, and both derived condition levels from it (rule 14,
    parked): the canonical advert, never a mix. The house type and the condition are the property's
    own (#2574): what most adverts state, so a switch of the canonical advert changes neither. The
    two write-only columns are not written (W6 dropped them, migration 618)."""
    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    for column in ADVERT_FIELDS:
        assert _rhs(setc, column).startswith("c."), f"{column} must be the canonical advert's"
    for gone in ("price_per_m2_source", "distinct_site_count"):
        assert gone not in _RECOMPUTE_BATCH_SQL
    assert (_rhs(setc, "subtype"), _rhs(setc, "condition")) == ("sd.subtype", "sd.condition")
    sql = " ".join(_RECOMPUTE_BATCH_SQL.split())
    assert "CASE WHEN k.category_main IS NOT DISTINCT FROM c.category_main THEN k.subtype END" in sql
    assert "ORDER BY v.live DESC, CASE WHEN v.live > 0 THEN 0 ELSE v.ads END DESC, v.first_rank" in sql


def test_every_physical_fact_is_the_first_non_empty_value_in_the_same_order():
    import re

    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    rollup = _child_agg(_RECOMPUTE_BATCH_SQL)
    for column in PHYSICAL_FACTS:
        assert _rhs(setc, column) == f"r.{column}"
        assert re.search(
            rf"\(array_agg\(k\.{column} ORDER BY k\.canonical_rank\) "
            rf"FILTER \(WHERE k\.{column} IS NOT NULL\)\)\[1\] AS {column}", rollup,
        ), f"{column} must be the first non-empty value in the canonical order"
    assert "bool_or(k.is_active) AS is_active" in rollup, "a property is live while ANY advert is"


def test_the_six_amenities_are_a_union_over_every_advert():
    """MS6: yes when any advert says yes, active or not; no order decides an amenity."""
    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    rollup = _child_agg(_RECOMPUTE_BATCH_SQL)
    for column in AMENITIES:
        assert _rhs(setc, column) == f"r.{column}"
        assert f"bool_or(k.{column}) AS {column}," in rollup
        assert f"array_agg(k.{column}" not in rollup


def test_the_energy_rating_is_the_best_class_any_advert_states():
    """MS6 (ruling 2026-11-05): the lowest letter over every advert, active or not; no order
    decides it, so a first advert's placeholder G never hides a sibling's stated class."""
    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    rollup = _child_agg(_RECOMPUTE_BATCH_SQL)
    assert _rhs(setc, "energy_rating") == "r.energy_rating"
    assert "min(k.energy_rating) AS energy_rating" in rollup
    assert "array_agg(k.energy_rating" not in rollup


def test_one_newest_ad_date_per_offered_portal_and_the_two_portal_lists():
    """MS19: a dated column per `PORTAL_OPTIONS` code, each added by a migration; two sorted lists."""
    import re

    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL
    from toolkit.filter_registry import PORTAL_OPTIONS

    codes = [o.value for o in PORTAL_OPTIONS]
    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    assert re.findall(r"^\s*newest_ad_at_(\w+) = r\.newest_ad_at_\1,$", setc, re.M) == codes
    assert len(re.findall(r"newest_ad_at_\w+ =", setc)) == len(codes)
    rollup = _child_agg(_RECOMPUTE_BATCH_SQL)
    migrations = " ".join(
        " ".join(path.read_text(encoding="utf-8").split()) for path in MIGRATIONS.glob("*.sql"))
    for code in codes:
        assert (f"max(k.first_seen_at) FILTER (WHERE k.source = '{code}') "
                f"AS newest_ad_at_{code},") in rollup
        assert f"add column if not exists newest_ad_at_{code} timestamptz" in migrations, code
    assert "array_agg(DISTINCT k.source ORDER BY k.source) AS all_sources," in rollup
    assert ("coalesce(array_agg(DISTINCT k.source ORDER BY k.source) FILTER (WHERE k.is_active), "
            "ARRAY[]::text[]) AS active_sources,") in rollup
    for column in ("all_sources", "active_sources"):
        assert _rhs(setc, column) == f"r.{column}"


def test_a_tenth_portal_is_offered_only_with_its_read_model_lines():
    """MS19 (migration 590): a PORTAL_OPTIONS code is a portal Browse can order by only when
    the latest browse_projection projects its date and the latest rebuild_browse_list builds
    and renames its partial index. With the properties column above, a portal needs all three
    before it can be offered — the tenth (`web`) got them from migration 649, the eleventh
    (`file`) from 782."""
    from tests.migration_defs import latest_definition
    from tests.test_browse_read_path_guardrail import _latest_migration_defining
    from tests.test_location_w3_projection import _columns, _sql
    from toolkit.filter_registry import PORTAL_OPTIONS

    codes = [o.value for o in PORTAL_OPTIONS]
    view = _latest_migration_defining("browse_projection").name
    columns = _columns(_sql(view), "browse_projection")
    # 590's nine are one contiguous block after the two lists and the ad count. Every portal
    # since is appended LAST (584's recipe: browse_list can only grow at its end, and
    # sync_browse_list's insert is positional), so each later date follows the block, in
    # PORTAL_OPTIONS order, with other appended columns allowed between.
    first, later = codes[:9], codes[9:]
    at = columns.index("all_sources")
    assert columns[at:at + len(first) + 3] == [
        "all_sources", "active_sources", "source_count", *(f"newest_ad_at_{c}" for c in first)]
    after = columns[at + len(first) + 3:]
    assert [c for c in after if c.startswith("newest_ad_at_")] == [
        f"newest_ad_at_{c}" for c in later]
    # The function's own body: a migration's gates may name the index too (649's do).
    text = " ".join(latest_definition("rebuild_browse_list").read_text(encoding="utf-8").split())
    at = text.lower().index("create or replace function public.rebuild_browse_list(")
    rebuild = text[at:text.index("$function$;", at)]
    for c in codes:
        assert (f"create index browse_list_next_newest_ad_at_{c}_idx on browse_list_next "
                f"(category_main, category_type, newest_ad_at_{c} desc, property_id desc) "
                f"where newest_ad_at_{c} is not null") in rebuild, c
        assert (f"alter index browse_list_next_newest_ad_at_{c}_idx rename to "
                f"browse_list_newest_ad_at_{c}_idx") in rebuild, c
    assert rebuild.count("browse_list_next_newest_ad_at_") == 2 * len(codes)


def test_the_price_history_is_the_canonical_adverts_lineage():
    """MS10: the price figures are `listing_price_history` of the canonical advert (migrations 768, 770), the one
    definition the broker book and the broker inventory read too, and the rollup spells no lineage and no percent
    of its own: "no change below two priced snapshots" is the function's `change_pct`."""

    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    sql = " ".join(_RECOMPUTE_BATCH_SQL.split())
    assert sql.startswith("WITH batch AS (")
    # One call per canonical advert, materialized: as a lateral in the UPDATE's FROM the planner re-ran
    # every aggregate of the batch once per advert (production, 2026-11-23).
    assert ("prices AS MATERIALIZED ( SELECT c.property_id AS pid, h.* FROM canon c "
            "CROSS JOIN LATERAL listing_price_history(c.id, NULL) h )") in sql
    assert "LEFT JOIN prices ph ON ph.pid = r.pid" in sql
    assert sql.count("listing_price_history(") == 1
    assert "total_price_change_pct = ph.change_pct," in sql
    for own in ("RECURSIVE", "listing_price_steps", "lineage", "/ ", "measure_price_change_pct", "price_points"):
        assert own not in sql
    from tests.migration_defs import latest_definition

    body = " ".join(latest_definition("listing_price_history").read_text().split())
    assert ("where l.property_id = k.pid and l.source = k.source "
            "and l.last_seen_at < k.first_seen_at and l.first_seen_at < k.first_seen_at") in body
    assert "order by l.last_seen_at desc, l.id desc limit 1" in body
    assert ("case when sp.price_points >= 2 "
            "then public.measure_price_change_pct(sp.first_price_czk, sp.last_price_czk) end") in body
    assert "::numeric /" not in body, "every percent is measure_price_change_pct"


def test_the_canonical_handover_is_stamped_for_the_price_alerts():
    """`repr_since` moves only when the canonical advert changes from one advert to another, or
    when a property the sweep reset to no ads (`source_count` 0, which only that reset writes)
    gains one, and both alert producers count only steps after it (migration 561). The city
    figures follow the LOCATION advert (ruling R7/R8, migration 636): their stamp clears when
    it changes, a reset property gaining one included (its pointer is NULL), and never on a
    canonical handover alone."""
    from api import notifications as nf
    from scripts.recompute_property_stats import _RECOMPUTE_BATCH_SQL

    setc = _set_clause(_RECOMPUTE_BATCH_SQL)
    assert _rhs(setc, "repr_since") == (
        "CASE WHEN p.repr_listing_ref_id <> c.id OR p.source_count = 0 THEN now() "
        "ELSE p.repr_since END")
    assert _rhs(setc, "city_proximity_computed_at") == (
        "CASE WHEN p.location_listing_ref_id IS DISTINCT FROM la.id "
        "THEN NULL ELSE p.city_proximity_computed_at END")
    assert ("add column if not exists repr_since timestamptz not null default '-infinity'"
            in " ".join(MIGRATION_561.read_text().split()))
    # Both notification producers read the one canonical-ad fragment (notifications W2a).
    assert "ps.scraped_at > p.repr_since" in nf._CANONICAL_PRICE_STEPS
    assert f"{nf._CANONICAL_PRICE_STEPS}, told AS (" in nf._MONITOR_PRICE_SQL


def test_a_property_with_no_ads_is_reset_to_no_ads_once():
    """The batch statement starts from the ads, so the sweep resets a childless property
    (2026-10-07: 65587, 65660 and 302257 still named ads that other properties held): inactive,
    neither handle of a canonical ad, no portals, a count of 0, every offered portal's date NULL.
    Status `active` only (a merge retires its loser), `repr_since` untouched, and only while a
    column still differs, so the daily sweep never rewrites a row it already reset."""
    import re

    from scripts.recompute_property_stats import _RECONCILE_CHILDLESS_SQL
    from toolkit.filter_registry import PORTAL_OPTIONS

    sql = " ".join(_RECONCILE_CHILDLESS_SQL.split())
    m = re.fullmatch(
        r"UPDATE properties p SET \((.+?)\) = \((.+?)\) WHERE p\.status = 'active' "
        r"AND NOT EXISTS \(SELECT 1 FROM listings l WHERE l\.property_id = p\.id\) "
        r"AND \((.+?)\) IS DISTINCT FROM \((.+?)\)", sql)
    assert m, sql
    columns, values, guarded, guard = (g.split(", ") for g in m.groups())
    assert dict(zip(columns, values, strict=True)) == {
        "is_active": "false", "repr_listing_ref_id": "NULL", "location_listing_ref_id": "NULL",
        "repr_listing_id": "NULL",
        "source_count": "0", "all_sources": "ARRAY[]::text[]", "active_sources": "ARRAY[]::text[]",
        **{f"newest_ad_at_{o.value}": "NULL" for o in PORTAL_OPTIONS}}
    assert guarded == [f"p.{c}" for c in columns] and guard == values
    assert "repr_since" not in sql


def test_the_rollup_writes_only_a_row_whose_rollup_changed():
    """#2514: the daily sweep rewrote every row, changed or not. Its guard compares exactly what the
    SET list writes, column for column and expression for expression, in both variants; only
    `stats_computed_at`, which would always differ, stays out of it. RED by: a column written but
    not compared (a row changed only there would be skipped) or compared but not written."""
    import re

    import scripts.recompute_property_stats as rps

    for sql in (rps._RECOMPUTE_BATCH_SQL, rps._RECOMPUTE_SCOPED_SQL):
        pairs = re.findall(r"^\s*(\w+)\s*=\s*(.+?),?$", _set_clause(sql), re.M)
        assert pairs[-1] == ("stats_computed_at", "now()")
        columns, values = zip(*pairs[:-1], strict=True)
        assert len(set(columns)) == len(columns) == len(rps._ROLLUP)
        guard = " ".join(sql.split("WHERE p.id = r.pid", 1)[1].split())
        assert guard == (f"AND ({', '.join(f'p.{c}' for c in columns)}) "
                         f"IS DISTINCT FROM ({', '.join(values)})")


def test_with_no_canonical_ad_a_property_leaves_the_read_models():
    """Why the reset needs no clause of its own in Browse or the map: the projection's consumer
    rule (rule 25) reads the location row of the LOCATION ad, joined on `location_listing_ref_id`
    (migration 636), which the reset NULLs with the canonical ad, so a NULL never passes it, and
    `browse_list` is its rows."""
    from tests.test_browse_read_path_guardrail import _latest_migration_defining, _strip_comments

    sql = _strip_comments(_latest_migration_defining("browse_projection").read_text())
    body = " ".join(sql[sql.lower().index("view browse_projection as"):].split(";", 1)[0].split())
    assert "left join listing_location ll on ll.listing_id = p.location_listing_ref_id" in body
    assert "(ll.geom IS NOT NULL OR ll.country_status = 'foreign')" in body


def test_the_reconcile_counts_the_properties_it_reset():
    """The count the sweep logs (`RECOMPUTE reconciled childless=`): the rows the reset wrote."""
    from scripts.recompute_property_stats import _RECONCILE_CHILDLESS_SQL, _reconcile_childless

    reset = _FakeConn(script=[(lambda s: s.startswith("UPDATE properties p SET (is_active,"),
                               [(65587,), (65660,), (302257,)])])
    assert _reconcile_childless(reset) == 3
    assert _sqls(reset) == [" ".join(_RECONCILE_CHILDLESS_SQL.split())]


def test_every_recompute_variant_carries_the_whole_statement():
    """The scoped variant is derived from the batch SQL by narrowing the batch
    CTE; if that ever becomes a copy, it must not lose a rule."""
    import scripts.recompute_property_stats as rps

    for sql in (rps._RECOMPUTE_BATCH_SQL, rps._RECOMPUTE_SCOPED_SQL):
        for rule in ("property_canonical_listings", "listing_price_history(", "city_proximity_computed_at",
                     "newest_ad_at_", "active_sources"):
            assert rule in sql
        assert "price_per_m2_source_id" not in sql


_RUNTIME_TREES = ("scraper", "scripts", "toolkit", "api", "autodedup", "location_data")
_INSERT_PROPERTIES = re.compile(r"insert\s+into\s+(public\.)?properties\b", re.IGNORECASE)


def _runtime_files_matching(pattern: re.Pattern[str]) -> list[str]:
    root = Path(__file__).resolve().parent.parent
    return sorted(
        str(path.relative_to(root))
        for top in _RUNTIME_TREES
        for path in (root / top).rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    )


def test_a_property_is_born_two_ways():
    """Rule 15: a property is born two ways and no third. (1) The straggler-attach: one bare INSERT
    (`scraper.db.NEW_SINGLETONS_SQL`) and the normal recompute, so no copy of the rollup can drift.
    (2) A tip (operator ruling 2026-12-02, #2722): `birth_tip_property()`, defined once by migration
    783, called only by the tip route (`api/tips.py`, reached only from POST /pipeline/tips)."""
    assert _runtime_files_matching(_INSERT_PROPERTIES) == ["scraper/db.py"]

    migrations = Path(__file__).resolve().parent.parent / "migrations"
    births = sorted(p.name for p in migrations.glob("*.sql")
                    if _INSERT_PROPERTIES.search(p.read_text(encoding="utf-8")))
    # 092 is the one-off backfill that created the first properties from the ads of the day.
    assert births == ["092_properties_backfill.sql", "783_property_tips.sql"], births
    tip_sql = (migrations / "783_property_tips.sql").read_text(encoding="utf-8")
    body = tip_sql.split("create or replace function public.birth_tip_property(", 1)[1].split("end $$;", 1)[0]
    assert len(_INSERT_PROPERTIES.findall(tip_sql)) == 1 and _INSERT_PROPERTIES.search(body)
    assert "session_user <> 'tenant_pool'" in body
    # The lifetime bound sits in the same function, before the insert, so no caller can birth past it.
    assert body.index("b.born < p_limit") < _INSERT_PROPERTIES.search(body).start()
    defined = [p.name for p in migrations.glob("*.sql")
               if "function public.birth_tip_property" in p.read_text(encoding="utf-8")]
    assert defined == ["783_property_tips.sql"], defined

    assert _runtime_files_matching(re.compile(r"birth_tip_property")) == ["api/tips.py"]
    assert _runtime_files_matching(re.compile(r"\bcreate_tip\(")) == ["api/main.py", "api/tips.py"]
    pytest.importorskip("fastapi")
    from api import main as api_main
    from fastapi.routing import APIRoute

    callers = sorted(f"{m} {r.path}" for r in api_main.app.routes if isinstance(r, APIRoute)
                     for m in r.methods if "create_tip(" in inspect.getsource(r.endpoint))
    assert callers == ["POST /pipeline/tips"], callers
