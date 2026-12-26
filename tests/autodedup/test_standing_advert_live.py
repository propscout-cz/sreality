"""E1003 on Postgres: a standing advert owes no pair on the store that evicts its rejects.

`test_neighbourhood.py` proves the rule through `SqlStore` on the in-memory stand-in for
Postgres, which answers each statement the way its author read it. Here the same worlds run
through `SqlStore` on the replayed schema, so the statements themselves answer: the ledger probe
(`RT_REJECT_LEDGER_HELD_SQL`), the eviction below `store_floor` and the pair rows' directions.
After every pass the rows, the ledger and the groups are the ones reached with the rule off, and
the rows and groups those of a fresh drain. A last round runs under a second calibration, so
the stamp moves and `RT_FP_UNCUT_SQL` names the neighbours of the old one. The three
generations are emptied before and after each world (`reset_generation`, which also clears
the lane's `scan_cursor` rows by name, as the sibling live tests do: the database is CI's own).
DB_RAILS_REQUIRED=1 turns a missing
TEST_DATABASE_URL in the migrations lane into a failure instead of a green skip.
"""

from __future__ import annotations

import os
import random
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from autodedup import incremental
from autodedup.dataset import Image, Listing
from autodedup.incremental import Limits, run_pass
from autodedup.incremental_lane import SqlStore, reset_generation
from autodedup.incremental_store import CohortFacts
from autodedup.model import hand_initialised
from tests.autodedup.fake_pg import LEDGER_KEY
from tests.autodedup.test_incremental import _calibration
from tests.autodedup.test_neighbourhood import Work, dataset, stamp, tight, world

_DB_URL = os.environ.get("TEST_DATABASE_URL")
_REQUIRED = os.environ.get("DB_RAILS_REQUIRED") == "1"

pytestmark = pytest.mark.skipif(
    not _DB_URL and not _REQUIRED,
    reason="TEST_DATABASE_URL not set — this rail runs in CI's migrations lane",
)

WORLDS = 24
FLOOR = 0.02


@pytest.fixture(scope="module")
def conn() -> Iterator[Any]:
    if not _DB_URL:
        pytest.fail(
            "DB_RAILS_REQUIRED=1 but TEST_DATABASE_URL is not set — the migrations lane "
            "is misconfigured and this rail would otherwise have skipped green."
        )
    import psycopg

    # prepare_threshold=None is the engine's connection (scraper.db.connect).
    with psycopg.connect(_DB_URL, autocommit=True, prepare_threshold=None) as c:
        yield c


def _pairs(conn: Any, generation: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("select listing_lo, listing_hi, zone, score, probes, from_lo, from_hi "
                    "from autodedup.pairs where generation = %s", (generation,))
        return {(lo, hi): (zone, score, sorted(probes), from_lo, from_hi)
                for lo, hi, zone, score, probes, from_lo, from_hi in cur.fetchall()}


def _ledger(conn: Any, generation: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("select listing_lo, listing_hi, dd_lo, dd_hi "
                    "from autodedup.rt_reject_ledger where generation = %s", (generation,))
        return {(lo, hi): (dd_lo, dd_hi) for lo, hi, dd_lo, dd_hi in cur.fetchall()}


def _groups(conn: Any, generation: str) -> set:
    with conn.cursor() as cur:
        cur.execute("select cluster_key, listing_id from autodedup.cluster_members "
                    "where generation = %s", (generation,))
        return set(cur.fetchall())


def test_on_postgres_a_standing_advert_owes_no_pair(
        conn: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    stood = held = uncut = evicted = stored = 0
    on, off, fresh = "e1003-on", "e1003-off", "e1003-fresh"
    for seed in range(WORLDS):
        rng = random.Random(seed)
        listings, images = world(rng, 12, 24)
        ids = sorted(listings)
        settings = replace(tight(rng, seed), max_candidates_per_listing=rng.randint(1, 3),
                           store_floor=FLOOR)
        first = _calibration(dataset(listings, images), settings)
        second = _calibration(dataset({i: listings[i] for i in ids[::2]}, images), settings)
        assert stamp(settings, first) != stamp(settings, second), seed
        rounds = [(listings, images, rng.sample(ids, len(ids)), first)]
        for step in range(1, 5):
            listings, images = dict(listings), dict(images)
            moved = rng.sample(ids, 5)
            for i in moved:
                listings[i] = replace(
                    listings[i], is_active=rng.random() < 0.5,
                    price=rng.choice([listings[rng.choice(ids)].price,
                                      (listings[i].price or 0.0) + 500.0]))
                if rng.random() < 0.4:
                    images[i] = [Image(listing_id=i, image_id=i * 10 + seq + 3 * step, seq=seq,
                                       phash=None, pop=1) for seq in range(3)]
            rounds.append((listings, images, moved + rng.sample(ids, 2),
                           first if step < 4 else second))
        batch = rng.choice([1, 3, 5])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
        seen: tuple[dict[int, Listing], dict[int, list[Image]]] = ({}, {})

        def drained(generation: str, work: Work, calibration: Any,
                    limits: Limits = limits) -> Any:
            # One transaction a pass, as the lane runs it: the ledger reads `now()`.
            with conn.transaction():
                return run_pass(SqlStore(conn, generation, store_floor=FLOOR, **LEDGER_KEY),
                                CohortFacts(dataset(*seen)), work, settings, hand_initialised(),
                                calibration, limits=limits, generation=generation)

        for generation in (on, off, fresh):
            reset_generation(conn, generation)
        try:
            for listings, images, claim, calibration in rounds:
                works = [Work([(i, False) for i in claim]) for _ in (on, off)]
                while not works[0].exhausted():
                    for item in works[0].claim(batch):
                        seen[0][item.listing_id] = listings[item.listing_id]
                        seen[1][item.listing_id] = images[item.listing_id]
                    out = drained(on, works[0], calibration)
                    with monkeypatch.context() as patch:
                        patch.setattr(incremental, "stands", lambda *a, **k: False)
                        drained(off, works[1], calibration)
                    stood += out.stood
                    held += out.ledger_held
                    uncut += out.uncut
                    rows = _pairs(conn, on)
                    assert rows == _pairs(conn, off), seed
                    assert _ledger(conn, on) == _ledger(conn, off), seed
                    assert _groups(conn, on) == _groups(conn, off), seed
                    if calibration is first:
                        reset_generation(conn, fresh)
                        drained(fresh, Work([(i, False) for i in sorted(seen[0])]), first,
                                Limits(max_listings=500, max_pairs=10 ** 9, max_component=400))
                        assert rows == _pairs(conn, fresh), seed
                        assert _groups(conn, on) == _groups(conn, fresh), seed
            # A stamped row without its guard source (stored before it was kept) is of this
            # stamp: `RT_FP_UNCUT_SQL` names a row by its stamp alone.
            with conn.transaction(), conn.cursor() as cur:
                cur.execute("update autodedup.rt_fp set source = null where generation = %s "
                            "and listing_id = %s", (on, ids[0]))
                cur.execute("update autodedup.rt_fp set cut = 'other' where generation = %s "
                            "and listing_id = %s", (on, ids[1]))
                store = SqlStore(conn, on, store_floor=FLOOR, **LEDGER_KEY)
                cur.execute("select cut from autodedup.rt_fp where generation = %s "
                            "and listing_id = %s", (on, ids[0]))
                assert store.uncut(ids[:2], cur.fetchone()[0]) == {ids[1]}, seed
            evicted += len(_ledger(conn, on))
            stored += len(_pairs(conn, on))
        finally:
            for generation in (on, off, fresh):
                reset_generation(conn, generation)
    assert stood > 100 and held > 0 and uncut > 0 and evicted > 50 and stored > 50
