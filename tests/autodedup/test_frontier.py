"""E1002: a pass leaves alone the neighbours whose retrieval a new advert cannot move, and the
final state stays a function of the corpus.

Three rules, each pinned here. (A) The neighbourhood of a changed advert is every listing that
PROBES one of its keys, which a listing one area band away does without posting the key: read
as the posters of the key alone, 12 of 400 random worlds ended in a state that followed the
arrival order. (B) A stored pair keeps both directions' probes in one set, so when the
recomputed side lets the pair go and the clean side keeps it, the clean side's retrieval is
read again for its own probes. (C) A neighbour whose fan-out cap is full, reached only through
the keys of adverts the pass first stores, is not recomputed when every one of them is vetoed,
sits in the exemption window or is first met after the place where the cap filled (its
frontier, kept by the store under the stamp it was read under).
"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any, Iterable

import pytest

from autodedup import harness
from autodedup.dataset import Dataset, Image, Listing, Location, Meta
from autodedup.incremental import (
    Calibration,
    Frontier,
    GuardRow,
    Keyer,
    Limits,
    WorkItem,
    frontier_stamp,
    probers,
    run_pass,
    unmoved_by_arrivals,
)
from autodedup.incremental_lane import SqlStore
from autodedup.incremental_store import CohortFacts, MemoryStore
from autodedup.model import hand_initialised
from autodedup.settings import Settings
from tests.autodedup.fake_pg import LEDGER_KEY, FakePg
from tests.autodedup.test_incremental import _calibration, _listing, _settings, _state

AREAS = (40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0)
GEN = "rt"
TEMPLATE = "Prodej bytu v cihlovem dome po rekonstrukci s balkonem a sklepem. " * 6


class NoFrontier(MemoryStore):
    """A store that never answers a frontier: every neighbour is recomputed."""

    def frontiers(self, stamp: str, ids: Iterable[int]) -> dict[int, Frontier]:
        return {}


class Work:
    """Claims of (listing, retire) in a fixed order."""

    def __init__(self, items: Iterable[tuple[int, bool]]) -> None:
        self.items = list(items)
        self.cursor = 0

    def claim(self, limit: int) -> list[WorkItem]:
        return [WorkItem(listing_id, "new", None, position, retire=gone)
                for position, (listing_id, gone) in enumerate(
                    self.items[self.cursor:self.cursor + limit], start=self.cursor + 1)]

    def commit(self, done: Iterable[WorkItem]) -> dict[str, Any]:
        positions = [int(item.cursor) for item in done if item.cursor is not None]
        if positions:
            self.cursor = max(positions)
        return {}

    def exhausted(self) -> bool:
        return self.cursor >= len(self.items)


def advert(rng: random.Random, listing_id: int) -> tuple[Listing, list[Image]]:
    """A flat of one quarter: a few addresses, eight areas across the bands, a body of its own
    or the shared template, sometimes a broker and one to three photographs of a small pool."""
    body = (" ".join(rng.choice("abcdefghijklmnop") * 5 + str(rng.randint(0, 9999))
                     for _ in range(40)) if rng.random() < 0.7 else TEMPLATE)
    listing = _listing(
        listing_id, area_m2=rng.choice(AREAS), disposition=rng.choice(["2+kk", "2+1", "3+kk", None]),
        floor=rng.choice([1, 2, 3, 4, None]), description=body,
        broker_key=rng.choice([None, "b1", "b2"]), price=float(rng.randint(3, 9)) * 1e6,
        source=rng.choice(["sreality", "idnes", "realitymix"]),
        location=Location(obec_kod=554782, cast_obce_kod=490245,
                          street_key=f"s{rng.randint(0, 3)}",
                          house_number_cp=str(rng.randint(1, 3)), lat=50.1, lon=14.4,
                          ruian_adm_kod=100 + listing_id % 50))
    images = [Image(listing_id=listing_id, image_id=listing_id * 10 + seq, seq=seq,
                    phash=rng.choice([11, 977, 5000011, 90000049])
                    + seq * (1 << 40) * rng.randint(0, 1), pop=1)
              for seq in range(rng.randint(1, 3))] if rng.random() < 0.6 else []
    return listing, images


def world(rng: random.Random, low: int, high: int) -> tuple[dict[int, Listing],
                                                             dict[int, list[Image]]]:
    listings: dict[int, Listing] = {}
    images: dict[int, list[Image]] = {}
    for listing_id in range(1000, 1000 + rng.randint(low, high)):
        listings[listing_id], images[listing_id] = advert(rng, listing_id)
    return listings, images


def dataset(listings: dict[int, Listing], images: dict[int, list[Image]]) -> Dataset:
    return Dataset(meta=Meta(), listings=dict(listings),
                   images_by_listing={i: v for i, v in images.items() if v and i in listings})


def tight(rng: random.Random, seed: int) -> Settings:
    """Caps of one to four and key limits of three, six or none: the cap and the exploded
    keys are what order can reach."""
    base = harness.named_settings("w37") if seed % 2 else _settings()
    return replace(base, max_candidates_per_listing=rng.randint(1, 4),
                   max_block_size=rng.choice([3, 6, 500]))


def drain(store: MemoryStore, ds: Dataset, settings: Settings, calibration: Calibration,
          items: Iterable[tuple[int, bool]], batch: int) -> list:
    work, facts, passes = Work(items), CohortFacts(ds), []
    limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
    while not work.exhausted():
        passes.append(run_pass(store, facts, work, settings, hand_initialised(), calibration,
                               limits=limits))
    return passes


def test_the_final_state_is_one_whatever_the_order_the_claim_and_the_frontier() -> None:
    """Random worlds drained in id, reversed and shuffled order, in claims of 1, 3 and 500,
    with the frontier and without: one state. (Rule A alone: 12 of 400 such worlds differed
    on the posters' neighbourhood; rule B: seed-99-like worlds, whose pair kept a probe of a
    direction it had lost.)"""
    unmoved = 0
    for seed in range(60):
        rng = random.Random(seed)
        listings, images = world(rng, 5, 14)
        ds, settings = dataset(listings, images), tight(rng, seed)
        calibration = _calibration(ds, settings)
        ids = sorted(listings)
        reference = NoFrontier()
        drain(reference, ds, settings, calibration, [(i, False) for i in ids], 500)
        want = _state(reference)
        for order in (ids, list(reversed(ids)), rng.sample(ids, len(ids))):
            for batch in (1, 3, 500):
                for kind in (MemoryStore, NoFrontier):
                    store = kind()
                    passes = drain(store, ds, settings, calibration,
                                   [(i, False) for i in order], batch)
                    assert _state(store) == want, (seed, order, batch, kind.__name__)
                    unmoved += sum(p.unmoved for p in passes)
    assert unmoved > 500, "a shortcut that never fires proves nothing"


def test_a_corpus_that_changes_ends_where_a_fresh_drain_of_it_does() -> None:
    """First a part of the corpus, then adverts that change their area band, disposition or
    body, adverts the scope drops and late arrivals, in random batches: the state is the fresh
    drain's of the final corpus, and a frontier written under another calibration is never
    used."""
    unmoved = stale = 0
    for seed in range(60):
        rng = random.Random(seed)
        listings, images = world(rng, 8, 14)
        late = set(rng.sample(sorted(listings), rng.randint(0, 3)))
        changed = set(rng.sample(sorted(set(listings) - late), rng.randint(1, 3)))
        retired = set(rng.sample(sorted(set(listings) - late - changed), rng.randint(0, 2)))
        after, after_images = dict(listings), dict(images)
        for listing_id in sorted(changed):
            how = rng.choice(["area", "dispo", "body", "all"])
            new, new_images = advert(rng, listing_id)
            if how == "all":
                after[listing_id], after_images[listing_id] = new, new_images
            else:
                after[listing_id] = replace(listings[listing_id], **{
                    "area": {"area_m2": rng.choice(AREAS)},
                    "dispo": {"disposition": rng.choice(["2+kk", "2+1", "3+kk"])},
                    "body": {"description": new.description}}[how])
        final = dataset({i: row for i, row in after.items() if i not in retired}, after_images)
        settings = tight(rng, seed)
        calibration = _calibration(final, settings)
        fresh = NoFrontier()
        drain(fresh, final, settings, calibration, [(i, False) for i in sorted(final.listings)],
              500)
        first = [(i, False) for i in rng.sample(sorted(set(listings) - late),
                                                 len(listings) - len(late))]
        second = ([(i, False) for i in sorted(changed | late)]
                  + [(i, True) for i in sorted(retired)])
        rng.shuffle(second)
        batches = rng.choice([1, 3, 500]), rng.choice([1, 2, 500])
        for kind in (NoFrontier, MemoryStore):
            store = kind()
            passes = drain(store, dataset(listings, images), settings, calibration, first,
                           batches[0])
            passes += drain(store, dataset(after, after_images), settings, calibration, second,
                            batches[1])
            assert _state(store) == _state(fresh), (seed, kind.__name__)
            unmoved += sum(p.unmoved for p in passes)
        # The same store under a calibration of another digest: every stored frontier was
        # written under another stamp, so the next arrival's neighbours are all recomputed.
        extra, extra_images = advert(rng, 5000)
        third = dataset({**final.listings, 5000: extra},
                        {**final.images_by_listing, 5000: extra_images})
        other = replace(calibration, n_listings=calibration.n_listings + 1)
        stale += sum(p.unmoved for p in drain(store, third, settings, other, [(5000, False)], 1))
    assert unmoved > 50 and stale == 0


def test_the_stamp_moves_with_the_calibration_the_settings_and_the_model() -> None:
    ds = dataset(*world(random.Random(1), 6, 6))
    settings, model = _settings(), hand_initialised()
    calibration = _calibration(ds, settings)
    stamp = frontier_stamp(settings, model, calibration)
    assert stamp == frontier_stamp(settings, model, replace(calibration, built_at="later"))
    assert stamp != frontier_stamp(settings, model,
                                   replace(calibration, n_listings=calibration.n_listings + 1))
    assert stamp != frontier_stamp(replace(settings, max_candidates_per_listing=7), model,
                                   calibration)
    store = MemoryStore()
    store.put_frontiers(stamp, {1: ("addr", "k", 2), 3: ("text", "t", 4)})
    assert store.frontiers(stamp, [1, 3, 5]) == {1: ("addr", "k", 2), 3: ("text", "t", 4)}
    assert store.frontiers("another", [1, 3]) == {}
    store.put_frontiers(stamp, {1: None})
    assert store.frontiers(stamp, [1, 3]) == {3: ("text", "t", 4)}


def test_the_probers_of_a_banded_key_sit_one_band_either_side() -> None:
    ds = dataset(*world(random.Random(2), 6, 6))
    settings = harness.named_settings("w37")
    keyer = Keyer(settings, _calibration(ds, settings))
    area = ("attr_area", "c490245\x1fbyt\x1fprodej\x1f41")
    found = probers(keyer, [area, ("addr", "554782\x1fs1\x1f2")])
    head = area[1].rpartition("\x1f")[0]
    assert {token for probe, token in found if probe == "attr_area"} == {
        f"{head}\x1f{band}" for band in (40, 41, 42)}
    assert ("addr", "554782\x1fs1\x1f2") in found


def _row(listing_id: int, area: float = 60.0, disposition: str = "2+kk") -> GuardRow:
    return GuardRow(listing_id, "byt", "prodej", area, disposition, 3, "idnes", None)


def test_what_a_new_advert_can_and_cannot_move() -> None:
    """A neighbour that posts an address key and one text band, its cap filled by listing 50
    under the text key. Behind the frontier, vetoed or in the exemption window: unmoved.
    Ahead of it, under an earlier probe or under the same key with a lower id: recomputed."""
    ds = dataset(*world(random.Random(3), 6, 6))
    settings = harness.named_settings("w37")
    keyer = Keyer(settings, _calibration(ds, settings))
    posted = [("addr", "a"), ("text", "0\x1f7"), ("attr_dispo", "d")]
    frontier: Frontier = ("text", "0\x1f7", 50)
    side = _row(1)

    def unmoved(key: tuple[str, str], other: GuardRow) -> bool:
        return unmoved_by_arrivals(side, posted, frontier, {key: [other.listing_id]},
                                   {other.listing_id: other}, keyer, settings)

    assert unmoved(("attr_dispo", "d"), _row(40)), "a later probe is behind the frontier"
    assert unmoved(("text", "0\x1f7"), _row(60)), "the frontier's key, a higher id"
    assert not unmoved(("text", "0\x1f7"), _row(40)), "the frontier's key, a lower id"
    assert not unmoved(("addr", "a"), _row(60)), "an earlier probe"
    assert unmoved(("addr", "a"), _row(60, disposition="3+1")), "the rule floor refuses it"
    assert unmoved(("addr", "a"), _row(60, area=70.0)), "a full cap leaves the window no seat"
    assert unmoved(("broker", "elsewhere"), _row(40)), "a key the neighbour does not probe"
    assert not unmoved_by_arrivals(side, posted, ("text", "gone", 50), {("addr", "a"): [60]},
                                   {60: _row(60)}, keyer, settings), "an unknown frontier key"


def test_a_frontier_inside_a_loose_photo_probe_is_not_judged() -> None:
    ds = dataset(*world(random.Random(4), 6, 6))
    settings = harness.named_settings("w37")
    keyer = Keyer(settings, _calibration(ds, settings))
    one = [("phash", "0\x1f5"), ("text", "0\x1f7")]
    two = [("phash", "0\x1f5"), ("phash", "0\x1f6"), ("text", "0\x1f7")]
    arrivals, guards = {("phash", "0\x1f5"): [60]}, {60: _row(60)}
    assert unmoved_by_arrivals(_row(1), one, ("phash", "0\x1f5", 50), arrivals, guards, keyer,
                               settings)
    assert not unmoved_by_arrivals(_row(1), two, ("phash", "0\x1f5", 50), arrivals, guards,
                                   keyer, settings), "two anchors on one band: order unknown"
    assert unmoved_by_arrivals(_row(1), two, ("phash", "0\x1f5", 50),
                               {("text", "0\x1f7"): [60]}, guards, keyer, settings)


# ------------------------------------------------------------------ the SQL store's half


def _sql_world(seed: int) -> tuple[Dataset, Settings, Calibration, list[tuple[int, bool]]]:
    rng = random.Random(seed)
    ds = dataset(*world(rng, 14, 22))
    settings = replace(_settings(), max_candidates_per_listing=2)
    order = [(listing_id, False) for listing_id in sorted(ds.listings)]
    rng.shuffle(order)
    return ds, settings, _calibration(ds, settings), order


def test_the_sql_store_keeps_the_frontiers_the_twin_keeps() -> None:
    kept = 0
    for seed in range(6):
        ds, settings, calibration, order = _sql_world(seed)
        memory = MemoryStore()
        drain(memory, ds, settings, calibration, order, batch=3)
        conn = FakePg()
        store = SqlStore(conn, GEN, store_floor=0.0, **LEDGER_KEY)
        passes = drain(store, ds, settings, calibration, order, batch=3)
        assert {i: row for (gen, i), row in conn.frontier.items() if gen == GEN} == {
            i: (stamp, *frontier) for i, (stamp, frontier) in memory.frontier.items()}
        stamp = frontier_stamp(settings, hand_initialised(), calibration)
        assert store.frontiers(stamp, sorted(ds.listings)) == memory.frontiers(
            stamp, sorted(ds.listings))
        assert store.frontiers("another stamp", sorted(ds.listings)) == {}
        assert sum(p.unmoved for p in passes) == sum(
            p.unmoved for p in drain(MemoryStore(), ds, settings, calibration, order, batch=3))
        kept += len(conn.frontier)
    assert kept, "no world filled a cap: the comparison compared nothing"


class _DiesAtTheFrontier(SqlStore):
    def put_frontiers(self, stamp: str, rows: Any) -> None:
        raise RuntimeError("the worker died between the pairs and the frontier")


def test_a_pass_that_dies_before_its_frontier_is_written_leaves_the_store_as_it_was() -> None:
    """The pass is one transaction (E75): the fingerprints it stored and the frontier rows read
    off them go together or not at all, so no frontier ever describes postings the store lost
    and no posting sits beside the frontier of the retrieval before it."""
    ds, settings, calibration, order = _sql_world(1)
    conn = FakePg()
    drain(SqlStore(conn, GEN, store_floor=0.0, **LEDGER_KEY), ds, settings, calibration,
          order[:-4], batch=3)
    before = conn.snapshot()
    dying = _DiesAtTheFrontier(conn, GEN, store_floor=0.0, **LEDGER_KEY)
    work, limits = Work(order), Limits(max_listings=3, max_pairs=10 ** 9, max_component=400)
    work.cursor = len(order) - 4
    with pytest.raises(RuntimeError), conn.transaction():
        run_pass(dying, CohortFacts(ds), work, settings, hand_initialised(), calibration,
                 limits=limits)
    assert conn.snapshot() == before
