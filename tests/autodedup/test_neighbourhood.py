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
