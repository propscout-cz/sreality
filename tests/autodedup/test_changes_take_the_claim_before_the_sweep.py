"""Changes and delistings take what the arrivals leave of a claim, before the sweep (E1009).

On 2026-12-24 the changed and the flipped cursor both stood two days behind (3,044 in-scope
changes over 1,801 adverts, 4,632 delistings) while every pass gave twelve slots to the
rescore sweep: each forward feed was held to its fifth, and only the arrivals could take more.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from autodedup.incremental_lane import (
    CURSOR_CHANGED,
    CURSOR_FLIPPED,
    CURSOR_NEW,
    SqlWork,
    rescore_key,
)
from autodedup.incremental_scope import Scope, ScopeBlock
from tests.autodedup.fake_pg import FakePg

GEN = "rt"
TOWN = 563510
SCOPE = Scope((ScopeBlock("obec", TOWN),))
FIRST = 1_000


def _advert(db: FakePg, listing_id: int, town: int = TOWN) -> None:
    db.listings[listing_id] = {"id": listing_id, "is_active": True,
                               "first_seen_at": db.now - timedelta(days=3)}
    db.locations[listing_id] = {"obec_kod": town}
    db.snapshots.append({"id": FIRST + listing_id, "listing_id": listing_id,
                         "scraped_at": db.now - timedelta(days=3)})


def _changes(db: FakePg, ids: list[int]) -> list[int]:
    """One follow-on snapshot per id given, in that order; an id given twice changed twice."""
    for listing_id in ids:
        if listing_id not in db.listings:
            _advert(db, listing_id)
    start = max(row["id"] for row in db.snapshots) + 1
    for offset, listing_id in enumerate(ids):
        db.snapshots.append({"id": start + offset, "listing_id": listing_id,
                             "scraped_at": db.now - timedelta(hours=2)})
    return [start + offset for offset in range(len(ids))]


def _flips(db: FakePg, ids: range) -> None:
    for order, listing_id in enumerate(ids):
        _advert(db, listing_id)
        db.listings[listing_id].update(
            is_active=False, inactive_at=db.now - timedelta(hours=5) + timedelta(seconds=order))


def _sweep(db: FakePg, ids: range) -> dict[str, Any]:
    before = db.now - timedelta(hours=2)
    for listing_id in ids:
        db.locations[listing_id] = {"obec_kod": TOWN}
        db.rt_fp[(GEN, listing_id)] = {"is_active": True, "first_decided_at": before,
                                       "ev_complete": True, "block_key": None,
                                       "updated_at": before}
    record = {"since": db.now.isoformat(), "settings": "w31"}
    db.settings[rescore_key(GEN)] = dict(record)
    return record


def _work(db: FakePg, **kwargs: Any) -> SqlWork:
    return SqlWork(db, SCOPE, GEN, straggler_window=0, revive_slice=0, drift_slice=0,
                   enter_slice=0, evidence_slice=0, **kwargs)


def _seeded(db: FakePg) -> None:
    """The new feed has read every advert; the changed cursor stands before every change."""
    db.cursors[CURSOR_NEW] = {"last_listing_id": max(db.listings)}
    db.cursors[CURSOR_CHANGED] = {"last_snapshot_id": FIRST + max(db.listings)}


def _feeds(items: list[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in items:
        out[item.feed] = out.get(item.feed, 0) + 1
    return out


def test_a_change_backlog_takes_the_room_and_the_sweep_what_is_left() -> None:
    db = FakePg()
    snapshot_ids = _changes(db, list(range(101, 131)))
    _seeded(db)
    record = _sweep(db, range(1, 41))
    work = _work(db, rescore=record)
    items = work.claim(50)
    assert _feeds(items) == {"changed": 30, "rescore": 20}, "the sweep had 40 of these before"
    assert work.waiting["changed"] == 0
    work.commit(items)
    assert db.cursors[CURSOR_CHANGED]["last_snapshot_id"] == snapshot_ids[-1]


def test_changes_and_delistings_share_the_room_and_each_cursor_stops_at_its_last() -> None:
    db = FakePg()
    _flips(db, range(301, 401))
    snapshot_ids = _changes(db, list(range(101, 201)))
    _seeded(db)
    record = _sweep(db, range(1, 41))
    work = _work(db, rescore=record)
    items = work.claim(50)
    assert _feeds(items) == {"changed": 22, "flipped": 23, "rescore": 5}, (
        "a fifth each, the 25 left once the sweep has its tenth (the odd slot the delistings')")
    assert len(items) == work.claim_bound["limit"] == 50, "never a claim above the limit"
    assert work.waiting == {"new": 0, "changed": 78, "flipped": 77}
    assert work.claim_bound["cut"] is True
    work.commit(items)
    assert db.cursors[CURSOR_CHANGED]["last_snapshot_id"] == snapshot_ids[21]
    assert db.cursors[CURSOR_FLIPPED]["last_listing_id"] == 323
    assert db.cursors[CURSOR_FLIPPED]["watermark"] == db.listings[323]["inactive_at"]
    again = _work(db, rescore=record)
    rest = again.claim(50)
    assert [i.listing_id for i in rest if i.feed == "changed"] == list(range(123, 145))
    assert [i.listing_id for i in rest if i.feed == "flipped"] == list(range(324, 347))


def test_the_half_one_feed_does_not_need_goes_to_the_other() -> None:
    db = FakePg()
    _flips(db, range(301, 313))
    _changes(db, list(range(101, 201)))
    _seeded(db)
    work = _work(db)
    assert _feeds(work.claim(50)) == {"changed": 38, "flipped": 12}
    other = FakePg()
    _flips(other, range(301, 401))
    _changes(other, list(range(101, 113)))
    _seeded(other)
    assert _feeds(_work(other).claim(50)) == {"changed": 12, "flipped": 38}


def test_an_advert_that_changed_five_times_costs_one_slot_and_the_cursor_crosses_all() -> None:
    db = FakePg()
    order = [101, 102, 101, 101, 103, 101, 101] + list(range(104, 160)) + [101]
    snapshot_ids = _changes(db, order)
    _seeded(db)
    work = _work(db)
    items = work.claim(20)
    changed = [item.listing_id for item in items]
    assert changed == [101, 102, 101, 101] + list(range(103, 119)), (
        "the fifth is four snapshots as before; the room past it counts adverts")
    assert len(set(changed)) == 18
    work.commit(items)
    assert db.cursors[CURSOR_CHANGED]["last_snapshot_id"] == snapshot_ids[order.index(118)]
    tail = FakePg()
    last = _changes(tail, [101, 102, 103, 104, 105, 101, 102, 101])
    _seeded(tail)
    work = _work(tail)
    items = work.claim(5)
    assert [item.listing_id for item in items] == [101, 102, 103, 104, 105]
    assert work.waiting["changed"] == 0 and work.claim_bound["cut"] is False
    work.commit(items)
    assert tail.cursors[CURSOR_CHANGED]["last_snapshot_id"] == last[-1], (
        "the repeats past the last slot are the same reads: the cursor crosses them")


def test_the_arrivals_still_come_first() -> None:
    db = FakePg()
    _changes(db, list(range(101, 201)))
    db.cursors[CURSOR_CHANGED] = {"last_snapshot_id": FIRST + max(db.listings)}
    db.cursors[CURSOR_NEW] = {"last_listing_id": max(db.listings)}
    for listing_id in range(501, 571):
        db.listings[listing_id] = {"id": listing_id, "is_active": True,
                                   "first_seen_at": db.now - timedelta(hours=1)}
        db.locations[listing_id] = {"obec_kod": TOWN}
    work = _work(db)
    assert _feeds(work.claim(50)) == {"new": 40, "changed": 10}
    assert work.waiting == {"new": 30, "changed": 90, "flipped": 0}


def test_the_re_claims_riding_a_pass_keep_their_slots() -> None:
    db = FakePg()
    _flips(db, range(301, 401))
    _changes(db, list(range(101, 201)))
    _seeded(db)
    record = _sweep(db, range(1, 61))
    work = _work(db, stale_claims=list(range(1, 21)), stale_waiting=20, rescore=record)
    feeds = _feeds(work.claim(50))
    assert feeds == {"changed": 12, "flipped": 13, "rescore": 5, "stale": 20}, feeds
    assert sum(feeds.values()) == 50
    assert _feeds(work.claim(50)) == {"changed": 12, "flipped": 13, "rescore": 25}, (
        "a retry carries no re-claims (E960); the slots E1005 freed are the sweep's, as before, "
        "never the costliest rows' under the same deadline")


def test_at_the_cap_of_25_and_at_a_limit_of_one() -> None:
    db = FakePg()
    _flips(db, range(301, 401))
    _changes(db, list(range(101, 201)))
    _seeded(db)
    assert _feeds(_work(db).claim(25)) == {"changed": 12, "flipped": 13}
    record = _sweep(db, range(1, 41))
    assert _feeds(_work(db, rescore=record).claim(25)) == {
        "changed": 11, "flipped": 12, "rescore": 2}
    assert _feeds(_work(db, rescore=record).claim(1)) == {
        "changed": 1, "flipped": 1, "rescore": 1}, "each feed's one row, as before: no room"
