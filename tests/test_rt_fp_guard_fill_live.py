"""E1008 executed: the guard columns `put_cuts` fills on a row written before migration 769 are
the ones a refresh would write (`build_fingerprint` over the advert's own facts), a `floor` row
and a row whose advert has a snapshot the changed feed has not passed are left alone, and
nothing else on the row moves. Runs in CI's migrations job (`REQUIRED_DB`); conftest's `cur` rolls every test back.
"""

from __future__ import annotations

import uuid
from typing import Any

from autodedup.fingerprint import build_fingerprint
from autodedup.incremental_lane import CURSOR_CHANGED, SqlFacts, SqlStore
from autodedup.settings import Settings
from tests._live_property import REQUIRED_DB, _advert, _property, _snapshot

pytestmark = REQUIRED_DB

COLUMNS = "source, area_basis, block_key, ref_codes, cut, updated_at"


def _row(cur: Any, generation: str, listing_id: int) -> tuple:
    cur.execute(f"select {COLUMNS} from autodedup.rt_fp where generation = %s and listing_id = %s",
                (generation, listing_id))
    return cur.fetchone()


def _stored(cur: Any, generation: str, listing_id: int, source: str | None = None) -> None:
    cur.execute("insert into autodedup.rt_fp (generation, listing_id, source, updated_at) "
                "values (%s, %s, %s, now() - interval '30 days')", (generation, listing_id, source))


def _cursor(cur: Any, passed: int | None) -> None:
    cur.execute("delete from autodedup.scan_cursor where name = %s", (CURSOR_CHANGED,))
    if passed is not None:
        cur.execute("insert into autodedup.scan_cursor (name, last_snapshot_id) values (%s, %s)",
                    (CURSOR_CHANGED, passed))


def test_the_fill_writes_what_a_refresh_would_and_only_that(cur: Any) -> None:
    generation = f"e1008-{uuid.uuid4()}"
    pid = _property(cur)
    total = _advert(cur, pid, source="realitymix", area_basis="total")
    plain = _advert(cur, pid, source="bazos")
    floor = _advert(cur, pid, source="realitymix", area_basis="floor")
    waiting = _advert(cur, pid, source="realitymix", area_basis="usable")
    held = _advert(cur, pid, source="idnes")
    _cursor(cur, max(_snapshot(cur, i, 5_000_000, 48) for i in (total, plain, floor, waiting, held)))
    # A change the changed feed has not passed: its claim writes the whole row.
    _snapshot(cur, waiting, 4_900_000, 0.1)
    absent = 9_000_000_000_000
    for listing_id in (total, plain, floor, waiting, absent):
        _stored(cur, generation, listing_id)
    _stored(cur, generation, held, source="kept")
    _stored(cur, generation + "-other", total)
    before = {i: _row(cur, generation, i) for i in (total, plain)}

    store = SqlStore(cur.connection, generation, calibration_digest="c", model_version="m")
    store.put_cuts([total, plain, floor, waiting, absent, held], "stamp")

    facts = SqlFacts(cur.connection).facts([total, plain], clip=False)
    for listing_id in (total, plain):
        listing, images = facts[listing_id]
        fp = build_fingerprint(listing, images, Settings())
        row = _row(cur, generation, listing_id)
        assert row[:2] == (fp.source, fp.area_basis), "what a refresh of this advert writes"
        assert row[2:4] == (None, None), "the block key says where the POSTINGS are keyed"
        assert row[4] == "stamp" and row[5] == before[listing_id][5], "the rescore sweep owes it"
    assert _row(cur, generation, total)[:2] == ("realitymix", "total")
    assert store.guards_filled == 2 and store.sql["RT_FP_GUARD_FILL_SQL"][2] == 2
    # floor: its guard would answer the rule floor anew under a list already stamped.
    for listing_id in (floor, waiting, absent):
        assert _row(cur, generation, listing_id)[:2] == (None, None)
        assert _row(cur, generation, listing_id)[4] == "stamp", "skipped by the fill, not the stamp"
    assert _row(cur, generation, held)[:2] == ("kept", None), "a row with a source is not read"
    assert _row(cur, generation + "-other", total)[:2] == (None, None)


def test_with_no_changed_cursor_only_an_advert_with_no_snapshot_is_filled(cur: Any) -> None:
    generation = f"e1008-{uuid.uuid4()}"
    pid = _property(cur)
    seen, unseen = _advert(cur, pid, source="bazos"), _advert(cur, pid, source="idnes")
    _snapshot(cur, seen, 5_000_000, 48)
    _cursor(cur, None)
    for listing_id in (seen, unseen):
        _stored(cur, generation, listing_id)

    SqlStore(cur.connection, generation, calibration_digest="c", model_version="m").put_cuts(
        [seen, unseen], "stamp")

    assert _row(cur, generation, seen)[0] is None, "no cursor: every snapshot is past it"
    assert _row(cur, generation, unseen)[0] == "idnes"
