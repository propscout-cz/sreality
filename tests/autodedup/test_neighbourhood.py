"""E1002: a pass re-probes every listing that PROBES a claimed advert's key, leaves alone the
ones a new advert cannot reach, and the final state stays a function of the corpus.

Three rules, each pinned here. (A) The neighbourhood of a changed advert is every listing that
PROBES one of its keys, which a listing one area band away does without posting the key: read
as the posters of the key alone, 12 of 400 random worlds ended in a state that followed the
arrival order. (B) A stored pair keeps both directions' probes in one set, so when the
recomputed side lets the pair go and the clean side keeps it, the clean side's retrieval is
read again for its own probes. (C) A neighbour reached only through the keys of adverts the
pass first stores is not recomputed when the rule floor refuses every one of them: retrieval
passes over a vetoed candidate wherever it meets it.
"""

from __future__ import annotations

import dis
import random
from datetime import timedelta
from dataclasses import replace
from typing import Any, Iterable

import pytest

from autodedup import decide, harness, incremental
from autodedup.dataset import Dataset, Image, Listing, Location, Meta
from autodedup.incremental import (
    Calibration,
    GuardRow,
    Keyer,
    Limits,
    WorkItem,
    probers,
    run_pass,
    unreached_by_arrivals,
)
from autodedup.incremental_lane import SqlStore
from autodedup.incremental_store import CohortFacts, MemoryStore, Schedule
from autodedup.model import hand_initialised
from autodedup.settings import Settings
from tests.autodedup.fake_pg import LEDGER_KEY, FakePg
from tests.autodedup.test_incremental import _calibration, _listing, _settings, _state

AREAS = (40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0)
GEN = "rt"
TEMPLATE = "Prodej bytu v cihlovem dome po rekonstrukci s balkonem a sklepem. " * 6


@pytest.fixture(params=[True, False], ids=["shortcut", "every neighbour recomputed"])
def shortcut(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    if not request.param:
        monkeypatch.setattr(incremental, "unreached_by_arrivals", lambda *a, **k: False)
    return bool(request.param)


class Work:
    """Claims of (listing, retire) or (listing, retire, redecide) in a fixed order."""

    def __init__(self, items: Iterable[tuple]) -> None:
        self.items = list(items)
        self.cursor = 0

    def claim(self, limit: int) -> list[WorkItem]:
        return [WorkItem(item[0], "new", None, position, retire=item[1],
                         redecide=len(item) > 2 and item[2])
                for position, item in enumerate(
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


def stamp(settings: Settings, calibration: Calibration) -> str:
    return incremental.retrieval_stamp(settings, hand_initialised(), calibration)


def decisions(store: MemoryStore) -> tuple:
    """`_state` without the probe labels, which no decision reads."""
    pairs, groups = _state(store)
    return {key: row[:-1] for key, row in pairs.items()}, groups


def drain(store: MemoryStore, ds: Dataset, settings: Settings, calibration: Calibration,
          items: Iterable[tuple[int, bool]], batch: int) -> list:
    work, facts, passes = Work(items), CohortFacts(ds), []
    limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
    while not work.exhausted():
        passes.append(run_pass(store, facts, work, settings, hand_initialised(), calibration,
                               limits=limits))
    return passes


def test_the_final_state_is_one_whatever_the_order_and_the_claim(shortcut: bool) -> None:
    """Random worlds drained in id, reversed and shuffled order, in claims of 1, 3 and 500:
    one state, the bulk drain's. (Rule A alone: 12 of 400 such worlds differed on the posters'
    neighbourhood; rule B: worlds whose pair kept a probe of a direction it had lost.)"""
    unmoved = 0
    for seed in range(60):
        rng = random.Random(seed)
        listings, images = world(rng, 5, 14)
        ds, settings = dataset(listings, images), tight(rng, seed)
        calibration = _calibration(ds, settings)
        ids = sorted(listings)
        reference = MemoryStore()
        drain(reference, ds, settings, calibration, [(i, False) for i in ids], 500)
        want = _state(reference)
        for order in (ids, list(reversed(ids)), rng.sample(ids, len(ids))):
            for batch in (1, 3, 500):
                store = MemoryStore()
                passes = drain(store, ds, settings, calibration,
                               [(i, False) for i in order], batch)
                assert _state(store) == want, (seed, order, batch)
                unmoved += sum(p.unmoved for p in passes)
    assert (unmoved > 500) is shortcut, "a shortcut that never fires proves nothing"


def test_a_corpus_that_changes_ends_where_a_fresh_drain_of_it_does(shortcut: bool) -> None:
    """First a part of the corpus, then adverts that change their area band, disposition or
    body, adverts the scope drops and late arrivals, in random batches: the state is the fresh
    drain's of the final corpus."""
    unmoved = 0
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
        fresh = MemoryStore()
        drain(fresh, final, settings, calibration, [(i, False) for i in sorted(final.listings)],
              500)
        first = [(i, False) for i in rng.sample(sorted(set(listings) - late),
                                                 len(listings) - len(late))]
        second = ([(i, False) for i in sorted(changed | late)]
                  + [(i, True) for i in sorted(retired)])
        rng.shuffle(second)
        store = MemoryStore()
        passes = drain(store, dataset(listings, images), settings, calibration, first,
                       rng.choice([1, 3, 500]))
        passes += drain(store, dataset(after, after_images), settings, calibration, second,
                        rng.choice([1, 2, 500]))
        assert _state(store) == _state(fresh), seed
        unmoved += sum(p.unmoved for p in passes)
    assert (unmoved > 50) is shortcut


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


def test_what_a_new_advert_can_and_cannot_reach() -> None:
    """A neighbour that posts an address key, one text band and a disposition key."""
    ds = dataset(*world(random.Random(3), 6, 6))
    settings = harness.named_settings("w37")
    keyer = Keyer(settings, _calibration(ds, settings))
    posted = [("addr", "a"), ("text", "0\x1f7"), ("attr_dispo", "d")]
    side = _row(1)

    def unreached(key: tuple[str, str], other: GuardRow) -> bool:
        return unreached_by_arrivals(side, posted, {key: [other.listing_id]},
                                     {other.listing_id: other}, keyer, settings)

    assert not unreached(("addr", "a"), _row(60)), "one the rule floor lets in"
    assert not unreached(("attr_dispo", "d"), _row(40)), "under any probe, full cap or not"
    assert unreached(("addr", "a"), _row(60, disposition="3+1")), "the rule floor refuses it"
    assert unreached(("addr", "a"), _row(60, area=90.0)), "an area gap past every exemption"
    assert not unreached(("addr", "a"), _row(60, area=70.0)), "the exemption window may seat it"
    assert unreached(("broker", "elsewhere"), _row(40)), "a key the neighbour does not probe"


# ------------------------------------------------------------------ the SQL store's half


def _sql_world(seed: int) -> tuple[Dataset, Settings, Calibration, list[tuple[int, bool]]]:
    rng = random.Random(seed)
    ds = dataset(*world(rng, 14, 22))
    settings = replace(_settings(), max_candidates_per_listing=2)
    order = [(listing_id, False) for listing_id in sorted(ds.listings)]
    rng.shuffle(order)
    return ds, settings, _calibration(ds, settings), order


def test_the_sql_store_leaves_alone_the_neighbours_the_twin_leaves_alone() -> None:
    unmoved = 0
    for seed in range(6):
        ds, settings, calibration, order = _sql_world(seed)
        memory = MemoryStore()
        twin = drain(memory, ds, settings, calibration, order, batch=3)
        conn = FakePg()
        store = SqlStore(conn, GEN, store_floor=0.0, **LEDGER_KEY)
        passes = drain(store, ds, settings, calibration, order, batch=3)
        assert [p.unmoved for p in passes] == [p.unmoved for p in twin]
        assert {(lo, hi): sorted(row["probes"]) for (gen, lo, hi), row in conn.pairs.items()
                if gen == GEN} == {key: sorted(row.probes) for key, row in memory.pairs.items()}
        assert {i: row.get("cut") for (gen, i), row in conn.rt_fp.items() if gen == GEN} == {
            i: row.cut for i, row in memory.fp.items()}
        assert set(row.cut for row in memory.fp.values()) == {stamp(settings, calibration)}
        unmoved += sum(p.unmoved for p in passes)
    assert unmoved, "no neighbour was left alone: the comparison compared nothing"


def _basis_world(seed: int) -> tuple[Dataset, Settings, Calibration]:
    """`world` under w37, each advert on an area basis: realitymix mostly `floor`, so pairs sit
    inside its exemption (8 to 15 % apart) and a guard that learns its basis answers anew."""
    rng = random.Random(seed)
    listings, images = world(rng, 14, 22)
    for listing in listings.values():
        listing.attrs = {"area_basis": (rng.choice(["floor", "floor", "usable"])
                                        if listing.source == "realitymix"
                                        else rng.choice(["usable", "total", None]))}
    ds = dataset(listings, images)
    settings = replace(harness.named_settings("w37"), max_candidates_per_listing=2)
    return ds, settings, _calibration(ds, settings)


def _passes(conn: FakePg, ds: Dataset, settings: Settings, calibration: Calibration,
            items: Iterable[tuple[int, bool]], released: set[int] | None = None) -> None:
    """A drain with a store per pass, as the lane builds them: nothing a pass cached is read by
    the next. `released` collects the neighbours the rule left alone."""
    work, facts = Work(items), CohortFacts(ds)
    limits = Limits(max_listings=3, max_pairs=10 ** 9, max_component=400)
    rule = incremental.unreached_by_arrivals

    def watched(guard: GuardRow, *args: Any, **kwargs: Any) -> bool:
        out = rule(guard, *args, **kwargs)
        if out and released is not None:
            released.add(guard.listing_id)
        return out

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(incremental, "unreached_by_arrivals", watched)
        while not work.exhausted():
            run_pass(SqlStore(conn, GEN, store_floor=0.0, **LEDGER_KEY), facts, work, settings,
                     hand_initialised(), calibration, limits=limits, generation=GEN)


def _verdicts(conn: FakePg) -> dict[tuple[int, int], tuple]:
    return {(lo, hi): (row["zone"], row["decision"], row["guard_veto"], sorted(row["probes"]))
            for (gen, lo, hi), row in conn.pairs.items() if gen == GEN}


def test_a_row_from_before_the_guard_columns_is_filled_and_nothing_else_moves() -> None:
    """E1008: a row written before migration 769 has no `source`, so the rule recomputes it at
    every pass. The pass that does writes the two guard columns unless the basis is `floor`,
    and the rule then leaves the filled row alone. Nothing else moves: the store ends where
    the same passes end with no fill, where every such row is recomputed at every pass. A
    `floor` row filled the same way breaks that (its guard answers anew, its stamped list does
    not), which is what the exclusion is for."""
    freed = filled_rows = floors = 0
    for seed in range(8):
        ds, settings, calibration = _basis_world(seed)
        for shuffle in range(3):
            order = sorted(ds.listings)
            random.Random(seed * 10 + shuffle).shuffle(order)
            half = len(order) // 2
            ends = []
            for fill in (False, True):
                conn = FakePg()
                _passes(conn, ds, settings, calibration, [(i, False) for i in order[:half]])
                if fill:   # the fake reads the two columns here; with no row it fills nothing
                    conn.listings = {i: {"source": row.source, "area_basis": row.area_basis}
                                     for i, row in ds.listings.items()}
                bare = {i: row for (gen, i), row in conn.rt_fp.items() if gen == GEN}
                for row in bare.values():
                    row["source"] = row["area_basis"] = None
                released: set[int] = set()
                _passes(conn, ds, settings, calibration, [(i, False) for i in order[half:]],
                        released)
                filled = {i for i, row in bare.items() if row["source"] is not None}
                assert bool(filled) is fill or not bare
                assert all(ds.listings[i].area_basis != "floor"
                           and bare[i]["source"] == ds.listings[i].source
                           and bare[i]["area_basis"] == ds.listings[i].area_basis for i in filled)
                assert not (released & set(bare)) - filled, "a row with no source was left alone"
                ends.append(_verdicts(conn))
            assert ends[0] == ends[1], (seed, shuffle)
            freed += len(released & filled)
            filled_rows += len(filled)
            floors += sum(ds.listings[i].area_basis == "floor" for i in set(bare) - filled)
    assert freed and filled_rows and floors, (freed, filled_rows, floors)


def test_a_filled_row_that_then_changes_stands_as_a_row_written_whole_does() -> None:
    """E1008 meets E1003. A changed advert stands only when its stored guard row equals today's.
    A filled row's does, so it stands on its first claim, exactly as the same row does when a
    refresh wrote it whole; a row left bare (a `floor` row in the fill arm, every bare row with
    no fill) does not stand until that claim has written its guard. Standing or not, the stored
    pairs end where the same passes end with no fill."""
    stood_filled = bare_floor = compared = 0
    for seed in range(8):
        ds, settings, calibration = _basis_world(seed)
        for shuffle in range(2):
            rng = random.Random(seed * 10 + shuffle)
            order = sorted(ds.listings)
            rng.shuffle(order)
            half = len(order) // 2
            flips = rng.sample(order[:half], min(4, half))
            after = dict(ds.listings)
            for i in flips:
                after[i] = replace(ds.listings[i], is_active=False,
                                   inactive_at="2026-03-05T08:00:00+00:00")
            final = Dataset(meta=ds.meta, listings=after,
                            images_by_listing=ds.images_by_listing)
            limits = Limits(max_listings=1, max_pairs=10 ** 9, max_component=400)
            stood: dict[str, dict[int, int]] = {}
            guards: dict[str, dict[int, Any]] = {}
            ends = {}
            for arm in ("whole", "bare", "fill"):
                conn = FakePg()
                _passes(conn, ds, settings, calibration, [(i, False) for i in order[:half]])
                if arm == "fill":
                    conn.listings = {i: {"source": row.source, "area_basis": row.area_basis}
                                     for i, row in ds.listings.items()}
                if arm != "whole":
                    for (gen, _i), row in conn.rt_fp.items():
                        if gen == GEN:
                            row["source"] = row["area_basis"] = None
                _passes(conn, ds, settings, calibration, [(i, False) for i in order[half:]])
                guards[arm] = {i: conn.rt_fp[(GEN, i)]["source"] for i in flips}
                stood[arm] = {}
                for i in flips:
                    work = Work([(i, False)])
                    out = run_pass(SqlStore(conn, GEN, store_floor=0.0, **LEDGER_KEY),
                                   CohortFacts(final), work, settings, hand_initialised(),
                                   calibration, limits=limits, generation=GEN)
                    stood[arm][i] = out.stood
                ends[arm] = _verdicts(conn)
            for i in flips:
                assert stood["bare"][i] == 0, "a row with no guard source stood"
                if guards["fill"][i] is not None:
                    assert ds.listings[i].area_basis != "floor"
                    assert stood["fill"][i] == stood["whole"][i], (seed, shuffle, i)
                    stood_filled += stood["fill"][i]
                else:
                    assert stood["fill"][i] == 0, "a row left bare stood on its first claim"
                    bare_floor += ds.listings[i].area_basis == "floor"
            assert ends["fill"] == ends["bare"], (seed, shuffle)
            compared += len(ends["fill"])
    # 47 filled rows stood, 17 floor rows stayed bare, 318 stored pairs compared (2026-12-25).
    assert stood_filled > 20 and bare_floor > 5 and compared > 100, (
        stood_filled, bare_floor, compared)


def test_a_re_cut_with_no_sweep_decides_the_same_at_every_pass_with_the_rule_and_without(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A re-cut moves exploded keys and price deciles under every listing without touching one,
    and three production paths re-cut with no sweep. A first part drained under one calibration
    and the rest under another: after EVERY pass the pairs, their zones, scores and reasons, and
    the groups are the ones the pass reaches with the rule switched off, because a neighbour
    whose retrieval was computed under another stamp is recomputed and stamped, and is left
    alone only from then on. The probe LABELS are not compared: a stored pair is the union of
    two directions, and a pair whose one side was stamped early can keep a label the other
    side's recompute would have dropped (19 of 74,695 pairs on town_555134, 2026-12-20, every
    one a `town` label; no decision reads a label)."""
    unmoved = recovered = 0
    for seed in range(40):
        rng = random.Random(seed)
        listings, images = world(rng, 10, 18)
        ids = rng.sample(sorted(listings), len(listings))
        cut = len(ids) // 2
        early = dataset({i: listings[i] for i in ids[:cut]}, images)
        ds, settings = dataset(listings, images), tight(rng, seed)
        before, after = _calibration(early, settings), _calibration(ds, settings)
        assert before.digest() != after.digest()
        batch = rng.choice([1, 3, 500])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
        stores = MemoryStore(), MemoryStore()
        works = [Work([(i, False) for i in ids]) for _ in stores]
        for store, work in zip(stores, works):
            drain(store, ds, settings, before, [(i, False) for i in ids[:cut]], batch)
            work.cursor = cut
        assert all(row.cut == stamp(settings, before) for row in stores[0].fp.values())
        while not works[0].exhausted():
            ruled = run_pass(stores[0], CohortFacts(ds), works[0], settings, hand_initialised(),
                             after, limits=limits)
            with monkeypatch.context() as patch:
                patch.setattr(incremental, "unreached_by_arrivals", lambda *a, **k: False)
                run_pass(stores[1], CohortFacts(ds), works[1], settings, hand_initialised(),
                         after, limits=limits)
            assert decisions(stores[0]) == decisions(stores[1]), seed
            unmoved += ruled.unmoved
        recovered += sum(row.cut == stamp(settings, after) for row in stores[0].fp.values())
    assert unmoved > 20 and recovered > 200


def test_a_neighbour_of_another_cut_is_recomputed_once_and_stamped() -> None:
    rng = random.Random(7)
    listings, images = world(rng, 14, 14)
    ds, settings = dataset(listings, images), _settings()
    calibration = _calibration(ds, settings)
    other = replace(calibration, n_listings=calibration.n_listings + 1)
    ids = sorted(listings)
    limits = Limits(max_listings=1, max_pairs=10 ** 9, max_component=400)
    store = MemoryStore()
    drain(store, ds, settings, calibration, [(i, False) for i in ids[:-2]], 500)
    work = Work([(i, False) for i in ids])
    work.cursor = len(ids) - 2
    first = run_pass(store, CohortFacts(ds), work, settings, hand_initialised(), other,
                     limits=limits)
    assert first.unmoved == 0 and first.dirty > 1, "every row is of the older cut"
    stamped = {i for i, row in store.fp.items() if row.cut == stamp(settings, other)}
    assert len(stamped) == first.dirty


def test_a_calibration_that_changes_ends_where_a_fresh_drain_does_once_every_advert_is_reread(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """`pair_veto` reads the two guard rows and the settings, nothing a later pass can change
    without touching an advert. A re-cut does change every retrieval (exploded keys, price
    deciles), which is why it is followed by a re-read of every advert (the rescore sweep): a
    first part drained under one calibration, the rest under another and then every advert
    re-read ends in the fresh drain's state, with the rule and without. (Before the re-read
    the two differ: a neighbour the rule leaves alone keeps the old cut's retrieval a pass
    longer than one recomputed by chance.)"""
    unmoved = 0
    for seed in range(40):
        rng = random.Random(seed)
        listings, images = world(rng, 10, 18)
        ids = rng.sample(sorted(listings), len(listings))
        cut = len(ids) // 2
        early = dataset({i: listings[i] for i in ids[:cut]}, images)
        ds, settings = dataset(listings, images), tight(rng, seed)
        before, after = _calibration(early, settings), _calibration(ds, settings)
        assert before.digest() != after.digest()
        batch = rng.choice([1, 3, 500])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
        fresh = MemoryStore()
        drain(fresh, ds, settings, after, [(i, False) for i in sorted(ids)], 500)
        for rule in (True, False):
            with monkeypatch.context() as patch:
                if not rule:
                    patch.setattr(incremental, "unreached_by_arrivals", lambda *a, **k: False)
                store = MemoryStore()
                drain(store, ds, settings, before, [(i, False) for i in ids[:cut]], batch)
                work = Work([(i, False) for i in ids])
                work.cursor = cut
                reread = Schedule(sorted(ids), redecide=True)
                for source in (work, reread):
                    while not source.exhausted():
                        unmoved += run_pass(store, CohortFacts(ds), source, settings,
                                            hand_initialised(), after, limits=limits).unmoved
                assert _state(store) == _state(fresh), (seed, rule)
    assert unmoved > 50


def test_a_decision_never_reads_the_probe_labels() -> None:
    """A stored pair keeps both directions' probes in one set, so a pair with one clean side can
    keep a label of an older cut until its other side is read again (19 of 74,695 pairs in the
    re-cut trial). The label is a record of how the pair was found: `decide_pair` hands it to
    `_decide_layers`, which never loads it, so no zone and no score can follow it."""
    def reads(function: Any) -> int:
        return sum(1 for op in dis.get_instructions(function)
                   if op.argval == "probes"
                   or (isinstance(op.argval, tuple) and "probes" in op.argval))

    assert reads(decide._decide_layers) == 0
    assert reads(decide.decide_pair) == 1, "handed on once, to `_decide_layers`"


def test_on_a_store_that_evicts_its_rejects_the_rule_owes_no_pair(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Production keeps a pair decided below `store_floor` only in the reject ledger, so a pair
    a pass does not want again cannot be found from the store. The neighbours the rule leaves
    alone are those whose every new arrival the rule floor refuses in both directions: no pair
    of theirs is owed. Drained through `SqlStore` at the production floor with caps of one to
    three, changes and flips among the claims: after every pass the pairs, the ledger and the
    groups are the ones reached with the rule switched off."""
    unmoved = evicted = stored = 0
    for seed in range(40):
        rng = random.Random(seed)
        listings, images = world(rng, 12, 20)
        ids = sorted(listings)
        settings = replace(_settings(), max_candidates_per_listing=rng.randint(1, 3),
                           store_floor=0.02)
        changed = dict(listings)
        for i in rng.sample(ids, 4):
            changed[i] = replace(listings[i], price=(listings[i].price or 0.0) + 1000.0,
                                 is_active=rng.random() < 0.5)
        first, second = dataset(listings, images), dataset(changed, images)
        calibration = _calibration(first, settings)
        order = rng.sample(ids, len(ids))
        claims = [(first, order[:len(order) // 2]), (second, order[len(order) // 2:]),
                  (second, rng.sample(ids, 6))]
        conns = FakePg(), FakePg()
        batch = rng.choice([1, 3, 5])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
        for ds, claim in claims:
            works = [Work([(i, False) for i in claim]) for _ in conns]
            while not works[0].exhausted():
                for ruled, (conn, work) in zip((True, False), zip(conns, works)):
                    conn.now += timedelta(seconds=60)
                    with monkeypatch.context() as patch:
                        if not ruled:
                            patch.setattr(incremental, "unreached_by_arrivals",
                                          lambda *a, **k: False)
                        out = run_pass(SqlStore(conn, GEN, store_floor=0.02, **LEDGER_KEY),
                                       CohortFacts(ds), work, settings, hand_initialised(),
                                       calibration, limits=limits, generation=GEN)
                    unmoved += out.unmoved if ruled else 0
                on, off = conns
                assert {k: (r["zone"], r["score"], sorted(r["probes"]))
                        for k, r in on.pairs.items()} == {
                    k: (r["zone"], r["score"], sorted(r["probes"]))
                    for k, r in off.pairs.items()}, seed
                assert set(on.reject_ledger) == set(off.reject_ledger), seed
                assert on.cluster_members == off.cluster_members, seed
        evicted += len(conns[0].reject_ledger)
        stored += len(conns[0].pairs)
    assert unmoved > 20 and evicted > 100 and stored > 100


def test_the_stamp_moves_with_the_engine_the_retrieval_code_and_the_calibration(
        monkeypatch: pytest.MonkeyPatch) -> None:
    ds = dataset(*world(random.Random(3), 8, 8))
    settings = _settings()
    calibration = _calibration(ds, settings)
    base = stamp(settings, calibration)
    assert stamp(settings, replace(calibration, n_listings=calibration.n_listings + 1)) != base
    assert stamp(replace(settings, max_candidates_per_listing=7), calibration) != base
    for name in ("DECISION_SOURCE_DIGEST", "RETRIEVAL_SOURCE_DIGEST"):
        with monkeypatch.context() as patch:
            patch.setattr(incremental, name, "deployed")
            assert stamp(settings, calibration) != base, name
    assert stamp(settings, calibration) == base


# ------------------------------------------------------------------ E1003: the keys that moved


def test_a_changed_advert_moves_only_the_neighbours_of_the_keys_it_gained_or_lost() -> None:
    """Flips, re-prices, new bodies, new galleries, new areas and whole new adverts over a
    drained world, re-claimed in random batches: the state is the fresh drain's of the changed
    corpus. A flip keeps its keys and its guard row, so its pass retrieves it alone."""
    alone = 0
    for seed in range(80):
        rng = random.Random(seed)
        listings, images = world(rng, 8, 18)
        ids = sorted(listings)
        after, after_images = dict(listings), dict(images)
        changed = rng.sample(ids, rng.randint(1, 6))
        flips = set()
        for i in changed:
            how = rng.choice(["flip", "flip", "cheaper", "price", "body", "photos", "area", "all"])
            new, new_images = advert(rng, i)
            if how == "flip":
                flips.add(i)
                after[i] = replace(listings[i], is_active=False,
                                   inactive_at="2026-03-05T08:00:00+00:00")
            elif how == "photos":
                after_images[i] = new_images
            elif how == "all":
                after[i], after_images[i] = new, new_images
            else:
                after[i] = replace(listings[i], **{
                    "cheaper": {"price": (listings[i].price or 0.0) + 1000.0},
                    "price": {"price": new.price}, "body": {"description": new.description},
                    "area": {"area_m2": new.area_m2}}[how])
        final = dataset(after, after_images)
        settings = tight(rng, seed)
        calibration = _calibration(final, settings)
        fresh = MemoryStore()
        drain(fresh, final, settings, calibration, [(i, False) for i in ids], 500)
        store = MemoryStore()
        drain(store, dataset(listings, images), settings, calibration,
              [(i, False) for i in rng.sample(ids, len(ids))], rng.choice([1, 3, 500]))
        for i in rng.sample(changed, len(changed)):
            (done,) = drain(store, final, settings, calibration, [(i, False)], 1)
            if i in flips:
                assert done.dirty == 1, (seed, i)
                alone += 1
        assert _state(store) == _state(fresh), seed
    assert alone > 40


def test_a_changed_advert_of_another_cut_moves_every_key_it_holds() -> None:
    rng = random.Random(5)
    listings, images = world(rng, 14, 14)
    ds, settings = dataset(listings, images), _settings()
    calibration = _calibration(ds, settings)
    other = replace(calibration, n_listings=calibration.n_listings + 1)
    ids = sorted(listings)
    store = MemoryStore()
    drain(store, ds, settings, calibration, [(i, False) for i in ids], 500)
    flipped = dict(listings)
    flipped[ids[0]] = replace(listings[ids[0]], is_active=False,
                              inactive_at="2026-03-05T08:00:00+00:00")
    (done,) = drain(store, dataset(flipped, images), settings, other, [(ids[0], False)], 1)
    assert done.dirty > 1, "its row was retrieved under another calibration"


def test_a_pair_only_the_clean_side_holds_is_decided_again_when_the_other_sides_evidence_moves(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap is per advert. With a cap of one, A holds C (one address, met first) and never
    X; X holds A through the body they share. A's photographs then arrive unhashed and its
    price moves inside its decile, so no key and no guard field of A moves, and the sweep
    re-claims it: the pass retrieves A alone, and the pair A-X, which only X's retrieval
    holds, is decided again on A's new facts and kept with X's probes."""
    a, c, x = 1000, 1001, 1002
    here = Location(obec_kod=554782, cast_obce_kod=490245, street_key="s1",
                    house_number_cp="1", lat=50.1, lon=14.4, ruian_adm_kod=101)
    there = replace(here, street_key="s2", house_number_cp="9", ruian_adm_kod=102)
    own = " ".join(letter * 5 + str(n) for n, letter in enumerate("abcdefghijklmnop" * 3))
    listings = {
        a: _listing(a, location=here, description=TEMPLATE, broker_key=None, price=5e6),
        c: _listing(c, location=here, description=own, broker_key=None, price=7e6),
        x: _listing(x, location=there, description=TEMPLATE, broker_key=None, price=5e6,
                    source="idnes")}
    settings = replace(_settings(), max_candidates_per_listing=1)
    before = dataset(listings, {})
    calibration = _calibration(before, settings)
    store = MemoryStore()
    drain(store, before, settings, calibration, [(i, False) for i in (a, c, x)], 500)
    held = store.pairs[(a, x)]
    assert (a, c) in store.pairs and "addr" not in held.probes, "X's direction alone"
    stamped = store.fp[x]

    moved = dict(listings)
    moved[a] = replace(listings[a], price=5e6 + 1000.0)
    photos = {a: [Image(listing_id=a, image_id=a * 10 + seq, seq=seq, phash=None, pop=1)
                  for seq in range(3)]}
    after = dataset(moved, photos)
    seen: list[tuple[int, int]] = []
    real = incremental.decide_pair

    def spy(fa: Any, fb: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(tuple(sorted((fa.listing_id, fb.listing_id))))
        return real(fa, fb, *args, **kwargs)

    monkeypatch.setattr(incremental, "decide_pair", spy)
    done = run_pass(store, CohortFacts(after), Schedule([a], redecide=True), settings,
                    hand_initialised(), calibration,
                    limits=Limits(max_listings=1, max_pairs=10 ** 9, max_component=400))
    monkeypatch.setattr(incremental, "decide_pair", real)
    assert done.dirty == 1 and store.fp[x] == stamped, "X is neither retrieved nor rewritten"
    assert (a, x) in seen and (a, c) in seen
    again = store.pairs[(a, x)]
    assert sorted(again.probes) == sorted(held.probes)
    assert float(again.score) != float(held.score), "decided on A's new facts"
    fresh = MemoryStore()
    drain(fresh, after, settings, calibration, [(i, False) for i in (a, c, x)], 500)
    assert _state(store) == _state(fresh)


def _rows(conn: FakePg) -> dict:
    return {key: (row["zone"], row["score"], sorted(row["probes"]), row["from_lo"],
                  row["from_hi"]) for key, row in conn.pairs.items()}


def _ledger(conn: FakePg) -> dict:
    return {key: (row["dd_lo"], row["dd_hi"]) for key, row in conn.reject_ledger.items()}


def test_on_a_store_that_evicts_its_rejects_a_standing_advert_owes_no_pair(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Production keeps a pair decided below `store_floor` only in the reject ledger. A pair
    only the OTHER side's retrieval holds (the cap is per advert) is then in no stored row, so
    a standing advert finds it through the ledger. Drained through `SqlStore` at the
    production floor with caps of one to three and exploded keys; then three rounds of flips,
    re-prices and photographs that arrive. An advert's facts move when it is
    claimed, so after EVERY pass the pair rows with their directions, the ledger and the groups
    are the ones reached with the rule off, and the rows and groups those of a fresh drain."""
    stood = held = evicted = stored = 0
    for seed in range(60):
        rng = random.Random(seed)
        listings, images = world(rng, 12, 24)
        ids = sorted(listings)
        settings = replace(tight(rng, seed), max_candidates_per_listing=rng.randint(1, 3),
                           store_floor=0.02)
        calibration = _calibration(dataset(listings, images), settings)
        rounds = [(listings, images, rng.sample(ids, len(ids)))]
        for step in range(1, 4):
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
            rounds.append((listings, images, moved + rng.sample(ids, 2)))
        conns = FakePg(), FakePg()
        batch = rng.choice([1, 3, 5])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400)
        seen: tuple[dict[int, Listing], dict[int, list[Image]]] = ({}, {})

        def drained(conn: FakePg, work: Work, limits: Limits = limits) -> Any:
            conn.now += timedelta(seconds=60)
            return run_pass(SqlStore(conn, GEN, store_floor=0.02, **LEDGER_KEY),
                            CohortFacts(dataset(*seen)), work, settings, hand_initialised(),
                            calibration, limits=limits, generation=GEN)

        for listings, images, claim in rounds:
            works = [Work([(i, False) for i in claim]) for _ in conns]
            while not works[0].exhausted():
                for item in works[0].claim(batch):
                    seen[0][item.listing_id] = listings[item.listing_id]
                    seen[1][item.listing_id] = images[item.listing_id]
                out = drained(conns[0], works[0])
                with monkeypatch.context() as patch:
                    patch.setattr(incremental, "stands", lambda *a, **k: False)
                    drained(conns[1], works[1])
                stood += out.stood
                held += out.ledger_held
                on, off = conns
                assert _rows(on) == _rows(off), seed
                assert _ledger(on) == _ledger(off), seed
                assert on.cluster_members == off.cluster_members, seed
                fresh = FakePg()
                drained(fresh, Work([(i, False) for i in sorted(seen[0])]),
                        Limits(max_listings=500, max_pairs=10 ** 9, max_component=400))
                assert _rows(on) == _rows(fresh), seed
                assert on.cluster_members == fresh.cluster_members, seed
        evicted += len(conns[0].reject_ledger)
        stored += len(conns[0].pairs)
    assert stood > 300 and held > 0 and evicted > 100 and stored > 100


def test_a_standing_advert_beside_arrivals_retirements_sweeps_rollbacks_and_a_stamp_move(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The same store, with everything a live claim mixes: adverts that arrive beside the ones
    that stand (so E1002's rule runs in the same pass), retirements, the sweep's re-claims,
    score chunks of one or two pairs, a pass its deadline stops (rolled back, its rejects
    salvaged) and one the pair budget refuses, both then run again. Half way the calibration
    is cut again, so the stamp moves: an advert stamped as somebody's neighbour then stands
    among neighbours of the old stamp, which the pass recomputes. In every third world some
    stamped rows lose their guard source first (rows from before it was kept): the stamp alone
    decides, so they are not recomputed for it. After EVERY pass the rows,
    the ledger and the groups are the rule-off arm's; after a re-read of every advert the rows
    and the groups are a fresh drain's."""
    stood = held = uncut = sourceless = stopped = refused = 0
    for seed in range(60):
        rng = random.Random(1000 + seed)
        listings, images = world(rng, 14, 24)
        ids = sorted(listings)
        late = rng.sample(ids, len(ids) // 4)
        early = [i for i in rng.sample(ids, len(ids)) if i not in late]
        settings = replace(tight(rng, seed), max_candidates_per_listing=rng.randint(1, 3),
                           store_floor=0.02)
        cuts = [_calibration(dataset({i: listings[i] for i in early}, images), settings),
                _calibration(dataset(listings, images), settings)]
        assert stamp(settings, cuts[0]) != stamp(settings, cuts[1])
        rounds: list[tuple[dict, dict, list[tuple], Calibration]] = [
            (listings, images, [(i, False) for i in early], cuts[0])]
        gone: set[int] = set()
        for step in range(1, 5):
            listings, images = dict(listings), dict(images)
            known = [i for i in ids if i not in late and i not in gone]
            moved = rng.sample(known, 5)
            for i in moved:
                listings[i] = replace(
                    listings[i], is_active=rng.random() < 0.5,
                    price=rng.choice([listings[rng.choice(ids)].price,
                                      (listings[i].price or 0.0) + 500.0]))
                if rng.random() < 0.4:
                    images[i] = [Image(listing_id=i, image_id=i * 10 + seq + 3 * step, seq=seq,
                                       phash=None, pop=1) for seq in range(3)]
            arrive, late = late[:2], late[2:]
            retire = rng.choice([i for i in known if i not in moved])
            gone.add(retire)
            claim = ([(i, False) for i in moved + arrive] + [(retire, True)]
                     + [(i, False, True) for i in rng.sample(known, 2) if i != retire])
            rounds.append((listings, images, rng.sample(claim, len(claim)), cuts[step > 2]))
        rounds.append((listings, images,
                       [(i, False, True) for i in ids if i not in late and i not in gone],
                       cuts[1]))
        conns = FakePg(), FakePg()
        batch = rng.choice([1, 3, 5])
        limits = Limits(max_listings=batch, max_pairs=10 ** 9, max_component=400,
                        score_chunk=rng.choice([1, 2, 5_000]))
        seen: tuple[dict[int, Listing], dict[int, list[Image]]] = ({}, {})

        def drained(conn: FakePg, work: Work, calibration: Calibration, limits: Limits = limits,
                    stop_after: int | None = None) -> Any:
            conn.now += timedelta(seconds=60)
            store = SqlStore(conn, GEN, store_floor=0.02, **LEDGER_KEY)
            checks = iter(range(stop_after or 0))
            before = conn.snapshot()
            try:
                return run_pass(store, CohortFacts(dataset(*seen)), work, settings,
                                hand_initialised(), calibration, limits=limits, generation=GEN,
                                stopping=(lambda: next(checks, None) is None)
                                if stop_after is not None else None)
            except incremental.PassStopped:
                conn.restore(before)
                store.salvage()
                return None

        for at, (listings, images, claim, calibration) in enumerate(rounds):
            if at == 2 and seed % 3 == 0:
                bare = rng.sample(sorted(i for _g, i in conns[0].rt_fp), 6)
                for conn in conns:
                    for i in bare:
                        conn.rt_fp[(GEN, i)]["source"] = None
                    store = SqlStore(conn, GEN, store_floor=0.02, **LEDGER_KEY)
                    assert not store.uncut(bare, stamp(settings, calibration)) - {
                        i for i in bare if conn.rt_fp[(GEN, i)].get("cut")
                        != stamp(settings, calibration)}
                sourceless += len(bare)
            works = [Work(claim) for _ in conns]
            while not works[0].exhausted():
                for item in works[0].claim(batch):
                    if item.retire:
                        seen[0].pop(item.listing_id, None)
                        seen[1].pop(item.listing_id, None)
                    else:
                        seen[0][item.listing_id] = listings[item.listing_id]
                        seen[1][item.listing_id] = images[item.listing_id]
                trouble = rng.random()
                outs = []
                for ruled, (conn, work) in zip((True, False), zip(conns, works)):
                    with monkeypatch.context() as patch:
                        if not ruled:
                            patch.setattr(incremental, "stands", lambda *a, **k: False)
                        out = None
                        if trouble < 0.15:
                            out = drained(conn, work, calibration,
                                          stop_after=int(trouble * 100))
                            stopped += out is None
                        elif trouble < 0.3:
                            out = drained(conn, work, calibration,
                                          replace(limits, max_pairs=0))
                            refused += bool(out.aborted)
                            out = None if out.aborted else out
                        outs.append(out or drained(conn, work, calibration))
                stood += outs[0].stood
                held += outs[0].ledger_held
                uncut += outs[0].uncut
                on, off = conns
                assert _rows(on) == _rows(off), seed
                assert _ledger(on) == _ledger(off), seed
                assert on.cluster_members == off.cluster_members, seed
        fresh = FakePg()
        drained(fresh, Work([(i, False) for i in sorted(seen[0])]), cuts[1],
                Limits(max_listings=500, max_pairs=10 ** 9, max_component=400))
        assert _rows(conns[0]) == _rows(fresh), seed
        assert conns[0].cluster_members == fresh.cluster_members, seed
    assert stood > 300 and held > 0 and uncut > 0 and stopped > 20 and refused > 20
    assert sourceless == 120
