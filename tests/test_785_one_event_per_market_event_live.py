"""Migrations 785 and 786, executed: one market event on one property is one notification per account, and the
watchdogs and collections that caught it are its trigger rows (operator ruling 2026-12-21). A price step a watchdog
and two collections catch is one event with three triggers; two watchdogs a property enters in one pass tell one
New match; a source that catches an event already told joins it and writes nothing; another account's event is its
own. Runs in CI's migrations job (`TEST_DATABASE_URL`); every test rolls back."""

from __future__ import annotations

from typing import Any

from tests._live_property import REQUIRED_DB, _account, _advert, _alert, _collection, _property, _snapshot
from tests.test_735_watchdog_notify_kinds_live import _old, _served, _watchdog, _watched

pytestmark = REQUIRED_DB


def _events(cur: Any, pid: int) -> list[tuple[str, str | None, list[Any], list[Any]]]:
    """Each unmarked event on `pid`: kind, event_ref, the watchdogs and the collections that caught it."""
    cur.execute(
        "SELECT d.change_kind, d.event_ref, "
        "  coalesce(array_agg(t.subscription_id ORDER BY t.subscription_id) "
        "           FILTER (WHERE t.subscription_id IS NOT NULL), '{}'), "
        "  coalesce(array_agg(t.collection_id ORDER BY t.collection_id) "
        "           FILTER (WHERE t.collection_id IS NOT NULL), '{}') "
        "FROM notification_dispatches d LEFT JOIN notification_dispatch_triggers t ON t.dispatch_id = d.id "
        "WHERE d.property_id = %s AND d.duplicate_of IS NULL GROUP BY d.id ORDER BY d.change_kind, d.event_ref",
        (pid,))
    return cur.fetchall()


def _dropped(cur: Any) -> tuple[int, int]:
    """A served property whose canonical ad dropped its price an hour ago; (property, the step's snapshot)."""
    pid = _property(cur)
    lid = _advert(cur, pid, source="bezrealitky", price=4_900_000)
    _served(cur, pid, lid)
    cur.execute("UPDATE properties SET repr_since = '-infinity', settled_at = now() - interval '20 days' "
                "WHERE id = %s", (pid,))
    _snapshot(cur, lid, 5_000_000, hours_ago=30)
    return pid, _snapshot(cur, lid, 4_900_000, hours_ago=1)


def test_a_price_drop_a_watchdog_and_two_collections_catch_is_one_event(cur: Any) -> None:
    from api import notifications as nf

    acc = _account(cur)
    pid, step = _dropped(cur)
    sid = _watchdog(cur, acc, ["price_drop"])
    one, two = _watched(cur, acc, pid, None), _watched(cur, acc, pid, None)

    stats = nf.match_changes_once(cur.connection)
    assert stats["subscriptions_failed"] == 0 and stats["changes_inserted"] == 1, "the event is written once"
    assert _events(cur, pid) == [("price_drop", str(step), [sid], sorted([one, two]))]

    again = nf.match_changes_once(cur.connection)
    assert again["changes_inserted"] == 0 and len(_events(cur, pid)) == 1, "a re-run adds nothing"
    cur.execute("SELECT count(*) FROM notification_dispatch_triggers t JOIN notification_dispatches d "
                "ON d.id = t.dispatch_id WHERE d.property_id = %s", (pid,))
    assert cur.fetchone()[0] == 3


def test_a_source_that_catches_an_event_already_told_joins_it(cur: Any) -> None:
    """A collection told the drop; a watchdog created over it later (its own pass) adds itself to that event,
    whose time and seen state stay as they were: no second notification."""
    from api import notifications as nf

    acc = _account(cur)
    pid, step = _dropped(cur)
    coll = _watched(cur, acc, pid, None)
    nf.match_changes_once(cur.connection)
    cur.execute("UPDATE notification_dispatches SET seen_at = now(), dispatched_at = now() - interval '10 minutes' "
                "WHERE property_id = %s RETURNING id, dispatched_at", (pid,))
    [(event, told_at)] = cur.fetchall()

    sid = _watchdog(cur, acc, ["price_drop"])
    assert nf.match_changes_once(cur.connection)["changes_inserted"] == 0
    assert _events(cur, pid) == [("price_drop", str(step), [sid], [coll])]
    cur.execute("SELECT id, dispatched_at, seen_at IS NOT NULL FROM notification_dispatches WHERE property_id = %s",
                (pid,))
    assert cur.fetchall() == [(event, told_at, True)]


def test_two_watchdogs_a_property_enters_in_one_pass_tell_one_new_match(cur: Any) -> None:
    from api import notifications as nf

    acc = _account(cur)
    first, second = _watchdog(cur, acc, ["new"]), _watchdog(cur, acc, ["new"])
    nf.match_once(cur.connection)  # the start: both slices taken, silently
    pid = _property(cur)
    _served(cur, pid, _advert(cur, pid, source="bezrealitky"))

    stats = nf.match_once(cur.connection)
    assert stats["subscriptions_failed"] == 0 and stats["matches_inserted"] == 1
    [(kind, ref, watchdogs, collections)] = _events(cur, pid)
    assert (kind, watchdogs, collections) == ("new", sorted([first, second]), []) and ref.isdigit()


def test_another_accounts_event_is_its_own(cur: Any) -> None:
    from api import notifications as nf

    mine, theirs = _account(cur), _account(cur)
    pid, step = _dropped(cur)
    a, b = _watched(cur, mine, pid, None), _watched(cur, theirs, pid, None)

    assert nf.match_changes_once(cur.connection)["collection_changes_inserted"] == 2
    cur.execute("SELECT d.account_id, t.account_id, t.collection_id FROM notification_dispatches d "
                "JOIN notification_dispatch_triggers t ON t.dispatch_id = d.id WHERE d.property_id = %s", (pid,))
    assert sorted(cur.fetchall(), key=str) == sorted([(mine, mine, a), (theirs, theirs, b)], key=str)


def test_an_event_outlives_the_first_source_that_caught_it(cur: Any) -> None:
    """A watchdog and a collection caught one drop. The feed finds the event under either source; deleting the
    watchdog leaves it in the feed for the collection and out of the watchdog's; an event only a deleted
    watchdog caught is hidden."""
    from api import notifications as nf

    acc = _account(cur)
    pid, _ = _dropped(cur)
    sid = _watchdog(cur, acc, ["price_drop"])
    coll = _watched(cur, acc, pid, None)
    alone, _ = _dropped(cur)
    nf.match_changes_once(cur.connection)

    def feed(**origin: Any) -> list[int]:
        rows = nf.list_dispatches(cur.connection, nf.FeedFilter(**origin))["data"]
        return sorted(r["property_id"] for r in rows if r["property_id"] in (pid, alone))

    assert feed() == feed(subscription_id=(sid,)) == feed(source_kind=("watchdog",)) == sorted([pid, alone])
    assert feed(collection_id=(coll,)) == feed(source_kind=("collection_monitor",)) == [pid]
    assert nf.get_subscription(cur.connection, str(sid))["dispatch_count"] == 2

    assert nf.delete_subscription(cur.connection, str(sid))
    assert feed() == feed(collection_id=(coll,)) == [pid]
    assert feed(subscription_id=(sid,)) == feed(source_kind=("watchdog",)) == []


def test_the_feed_row_names_who_caught_the_event_and_a_share_names_no_one(cur: Any) -> None:
    """The feed row lists the event's sources from its trigger rows, first catch first (here the collection, ten
    minutes before the watchdog joined), each with its live name; a deleted watchdog leaves the list. A share, the
    event with no property, lists none: it opens by share_kind and share_ref, a collection share's ref its collection
    (event_ref), and is named by the collection's live name. The share is written by the grant's own statement."""
    from api import notifications as nf
    from api import shares

    acc, sharer = _account(cur), _account(cur)
    pid, _ = _dropped(cur)
    coll = _watched(cur, acc, pid, None)
    cur.execute("UPDATE collections SET name = 'monitoring' WHERE id = %s", (coll,))
    nf.match_changes_once(cur.connection)
    cur.execute("UPDATE notification_dispatch_triggers SET created_at = now() - interval '10 minutes' "
                "WHERE collection_id = %s", (coll,))
    sid = _watchdog(cur, acc, ["price_drop"])
    cur.execute("UPDATE notification_subscriptions SET name = 'Domy - Praha' WHERE id = %s", (sid,))
    assert nf.match_changes_once(cur.connection)["changes_inserted"] == 0, "the watchdog joins the event"
    cur.execute("SELECT id FROM notification_dispatches WHERE property_id = %s", (pid,))
    [(event,)] = cur.fetchall()

    shared = _collection(cur, sharer)
    cur.execute("UPDATE collections SET name = 'Byty' WHERE id = %s", (shared,))
    cur.execute(shares._INSERT_SHARE_DISPATCH_SQL, shares._share_dispatch("shared_collection", sharer, acc, str(shared)))
    cur.execute("SELECT id FROM notification_dispatches WHERE account_id = %s AND property_id IS NULL", (acc,))
    [(share,)] = cur.fetchall()

    def rows() -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in nf.list_dispatches(cur.connection, limit=500)["data"]
                if r["id"] in (str(event), str(share))}

    feed = rows()
    assert feed[str(event)]["triggers"] == [
        {"kind": "collection_monitor", "id": str(coll), "name": "monitoring"},
        {"kind": "watchdog", "id": str(sid), "name": "Domy - Praha"},
    ]
    assert (feed[str(event)]["share_kind"], feed[str(event)]["share_ref"], feed[str(event)]["share_name"]) == (
        None, None, None)
    assert feed[str(share)]["triggers"] == []
    assert (feed[str(share)]["share_kind"], feed[str(share)]["share_ref"], feed[str(share)]["share_name"]) == (
        "collection", str(shared), "Byty")
    for gone in ("source_kind", "subscription_id", "subscription_name", "collection_id", "collection_name"):
        assert gone not in feed[str(event)] and gone not in feed[str(share)]

    assert nf.delete_subscription(cur.connection, str(sid))
    assert rows()[str(event)]["triggers"] == [{"kind": "collection_monitor", "id": str(coll), "name": "monitoring"}]

def test_a_merge_keeps_every_repeat_one_hop_from_its_event(cur: Any) -> None:
    """`r` repeats `q` on the retired property; the survivor holds `q`'s event as `s`. The merge marks `q` a
    repeat of `s`, and `r` then repeats `s` too: a tap on any of the three resolves in one hop."""
    from toolkit.property_carriers import Dispatches, MergeStep

    acc = _account(cur)
    (retired, _), (survivor, _) = _old(cur), _old(cur)
    wd, other = _watchdog(cur, acc, None), _watchdog(cur, acc, None)
    s = _alert(cur, acc, "new", watchdog=wd, property_id=survivor, event_ref="1000", ago="50 minutes")
    q = _alert(cur, acc, "new", watchdog=wd, property_id=retired, event_ref="1000", ago="40 minutes")
    r = _alert(cur, acc, "new", property_id=retired, event_ref="1001", ago="39 minutes", duplicate_of=q)
    cur.execute("INSERT INTO notification_dispatch_triggers (dispatch_id, account_id, subscription_id) "
                "VALUES (%s, %s, %s)", (q, acc, other))
    cur.execute("UPDATE notification_dispatches SET seen_at = now() WHERE id = %s", (q,))

    Dispatches().on_merge(cur, MergeStep(survivor=survivor, retired=retired, group="t", source="operator"))
    cur.execute("SELECT id, duplicate_of FROM notification_dispatches WHERE id = ANY(%s)", ([s, q, r],))
    assert dict(cur.fetchall()) == {s: None, q: s, r: s}
    cur.execute("SELECT dispatch_id, array_agg(subscription_id ORDER BY subscription_id) "
                "FROM notification_dispatch_triggers WHERE dispatch_id = ANY(%s) GROUP BY 1", ([s, q, r],))
    assert cur.fetchall() == [(s, sorted([wd, other]))], "the watchdog only the repeat had moved; the other was there"
    cur.execute("SELECT seen_at IS NOT NULL FROM notification_dispatches WHERE id = %s", (s,))
    assert cur.fetchone()[0], "the event was seen through its repeat"


def test_deleting_a_collection_never_deletes_an_event_another_source_caught(cur: Any) -> None:
    """The collection caught the drop first, a watchdog second. Deleting the collection takes its trigger row
    and nothing else: the event stays, for the watchdog, and no pass tells it again."""
    from api import notifications as nf

    acc = _account(cur)
    pid, _ = _dropped(cur)
    coll = _watched(cur, acc, pid, None)
    nf.match_changes_once(cur.connection)
    sid = _watchdog(cur, acc, ["price_drop"])
    nf.match_changes_once(cur.connection)
    cur.execute("SELECT id FROM notification_dispatches WHERE property_id = %s", (pid,))
    [(event,)] = cur.fetchall()

    cur.execute("DELETE FROM collections WHERE id = %s", (coll,))
    cur.execute("SELECT id FROM notification_dispatches WHERE property_id = %s", (pid,))
    assert cur.fetchall() == [(event,)]
    assert nf.match_changes_once(cur.connection)["changes_inserted"] == 0
    [row] = [r for r in nf.list_dispatches(cur.connection)["data"] if r["property_id"] == pid]
    assert [(t["kind"], t["id"]) for t in row["triggers"]] == [("watchdog", str(sid))]


def test_an_event_already_told_is_not_written_again(cur: Any) -> None:
    """A watchdog that catches a drop a collection told joins that row and writes no second one; a re-share of a
    collection writes no second share, though a share names no property (the identity is NULLS NOT DISTINCT)."""
    from api import notifications as nf
    from api import shares

    acc, sharer = _account(cur), _account(cur)
    pid, step = _dropped(cur)
    coll = _watched(cur, acc, pid, None)
    old = _alert(cur, acc, "price_drop", collection=coll, property_id=pid, event_ref=str(step))
    sid = _watchdog(cur, acc, ["price_drop"])

    assert nf.match_changes_once(cur.connection)["changes_inserted"] == 0
    cur.execute("SELECT id FROM notification_dispatches WHERE property_id = %s", (pid,))
    assert cur.fetchall() == [(old,)]
    assert _events(cur, pid) == [("price_drop", str(step), [sid], [coll])]

    _alert(cur, acc, "shared_collection", actor_account_id=sharer, event_ref=str(coll))
    cur.execute(shares._INSERT_SHARE_DISPATCH_SQL, shares._share_dispatch("shared_collection", sharer, acc, str(coll)))
    cur.execute("SELECT count(*) FROM notification_dispatches WHERE account_id = %s "
                "AND change_kind = 'shared_collection'", (acc,))
    assert cur.fetchone()[0] == 1
