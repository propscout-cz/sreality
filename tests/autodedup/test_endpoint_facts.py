"""E960: a pass reads full facts only for its claim and for the sides of the pairs it decides.

The probe-key neighbourhood (E71) is re-retrieved from the keys the store posts (`fp_key`) and
the guard columns its rows keep (`rt_fp`); whether a wanted pair is decided, and whether the
reject ledger answers it (E943), reads each side's row: its digest and its decision digest. A
side is read once the pair budget agreed, and only when a pair touching it is decided.

The gate is EQUIVALENCE with rows equal to facts: two FakePg stores over the same claims, one
pass holding every listing's facts, the other as shipped, equal after every pass in every table
a pass writes, the reject ledger included, while every row's digest and decision digest are its
listing's (asserted). Where a fact moves with no feed claiming its advert the rows are NOT the
facts: the pass then decides on the row, and the freshness rule (the review's probe, below) is
what keeps such a stored merge from being applied.
"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import timedelta
from typing import Any, Iterable

import pytest

from autodedup import harness, incremental
from autodedup import incremental_sql as S
from autodedup.dataset import Dataset, Image, Location, Meta
from autodedup.fingerprint import build_fingerprint
from autodedup.incremental import (
    Calibration,
    Keyer,
    Limits,
    PassResult,
    _fill,
    _Working,
    decision_digest,
    fp_digest,
    guard_row,
    retrieve,
    retrieve_posted,
    run_pass,
)
from autodedup.incremental_lane import SqlStore
from autodedup.incremental_store import CohortFacts, MemoryStore, Schedule
from autodedup.settings import Settings
from tests.autodedup.fake_pg import FakePg
from tests.autodedup.test_incremental import (
    QUARTER_GRAIN,
    _calibration,
    _dataset,
    _listing,
    _settings,
    arrival_order,
    quarter_grain_dataset,
)
from tests.autodedup.test_reject_ledger import (
    CLAIM,
    GEN,
    MODEL,
    WORDS,
    _db_state,
    _mixed_dataset,
)

READS = {"claim", "order", "digest", "decided", "cluster", "rail"}


def _everything(ids: Iterable[int]) -> type[_Working]:
    """The read before E960: every listing's facts in hand before the pass looks at one."""
    every = sorted(ids)

    class _HeldEverything(_Working):
        def ensure(self, ids: Iterable[int], *, clip: bool = False,
                   reason: str = "other") -> None:
            if not self.fps:
                super().ensure(every, reason="everything")
            super().ensure(ids, clip=clip, reason=reason)

    return _HeldEverything


class _Recording(CohortFacts):
    """The cohort's facts, keeping the ids each read asked for."""

    def __init__(self, ds: Dataset) -> None:
        super().__init__(ds)
        self.asked: set[int] = set()

    def facts(self, ids, *, clip=True):
        ids = list(ids)
        self.asked.update(ids)
        return super().facts(ids, clip=clip)


class _Engine:
    def __init__(self, order: Iterable[int], everything: bool) -> None:
        self.db = FakePg()
        self.work = Schedule(list(order))
        self.everything = everything

    def run(self, ds: Dataset, settings: Settings, calibration: Calibration,
            monkeypatch: pytest.MonkeyPatch, claims: list[int] | None = None,
            limits: Limits | None = None, redecide: bool = False
            ) -> tuple[PassResult, set[int]]:
        store = SqlStore(self.db, GEN, store_floor=settings.store_floor,
                         calibration_digest=calibration.digest())
        facts = _Recording(ds)
        with monkeypatch.context() as patch:
            if self.everything:
                patch.setattr(incremental, "_Working", _everything(ds.listings))
            work = self.work if claims is None else Schedule(claims, redecide=redecide)
            result = run_pass(store, facts, work, settings, MODEL, calibration,
                              limits=limits or Limits(max_listings=CLAIM, max_pairs=10 ** 9),
                              generation=GEN)
        return result, facts.asked


def _state(db: FakePg) -> dict[str, Any]:
    return {**_db_state(db), "ledger": {key: dict(row) for key, row in db.reject_ledger.items()}}


def _rows_are_the_facts(db: FakePg, ds: Dataset, settings: Settings) -> None:
    facts = CohortFacts(ds).facts(sorted(ds.listings), clip=False)
    for (_gen, listing_id), row in db.rt_fp.items():
        listing, images = facts[listing_id]
        assert row["fp_digest"] == fp_digest(build_fingerprint(listing, images, settings),
                                             images), listing_id
        assert row["dd"] == decision_digest(listing, images, settings), listing_id


def _lockstep(full: _Engine, narrow: _Engine, ds: Dataset, settings: Settings,
              calibration: Calibration, monkeypatch: pytest.MonkeyPatch,
              claims: list[int] | None = None) -> tuple[PassResult, PassResult, set[int]]:
    ref, _everything_asked = full.run(ds, settings, calibration, monkeypatch, claims)
    out, asked = narrow.run(ds, settings, calibration, monkeypatch, claims)
    assert not ref.aborted and not out.aborted
    assert _state(narrow.db) == _state(full.db)
    _rows_are_the_facts(narrow.db, ds, settings)
    assert set(out.reads) <= READS, out.reads
    assert sum(out.reads.values()) == len(asked)
    assert (out.wanted_pairs, out.pairs_scored, out.ledger_skipped) == (
        ref.wanted_pairs, ref.pairs_scored, ref.ledger_skipped)
    return ref, out, asked


# ------------------------------------------------------------------------------- the gate


@pytest.mark.parametrize("world", ["mixed", "quarter"])
@pytest.mark.parametrize("order_name", ["arrival", "reversed"])
def test_the_narrow_read_reaches_the_full_reads_state_after_every_pass(
        world: str, order_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    ds, settings = ((_mixed_dataset(), _settings()) if world == "mixed"
                    else (quarter_grain_dataset(), QUARTER_GRAIN))
    calibration = _calibration(ds, settings)
    order = arrival_order(ds) if order_name == "arrival" else list(reversed(arrival_order(ds)))
    full, narrow = _Engine(order, True), _Engine(order, False)
    while not narrow.work.exhausted():
        _lockstep(full, narrow, ds, settings, calibration, monkeypatch)
    if world == "quarter":
        return
    # E1002: a neighbour only new adverts reach is left alone or gains a pair, so a build's
    # passes may read every listing they retrieve; the disturbances below are changes, whose
    # neighbourhood is re-retrieved without being read.

    # The disturbances E943 pins, each claimed as its feed claims it: a re-price (`trigger`),
    # a body edit that keeps the SimHash, a broker identity, tags arriving; then a re-cut.
    randoms = sorted(i for i in ds.listings if i >= 7000)
    trigger = randoms[0]

    def disturb(target: int | None, mutate) -> tuple[PassResult, set[int]]:
        if target is not None:
            mutate(ds, target)
        ds.listings[trigger].price = (ds.listings[trigger].price or 0) + 10_000
        ds.listings[trigger].floor = (ds.listings[trigger].floor or 0) + 1
        claims = [trigger] if target is None else [trigger, target]
        _ref, out, asked = _lockstep(full, narrow, ds, settings, calibration, monkeypatch,
                                     claims)
        return out, asked

    def body(ds: Dataset, i: int) -> None:
        ds.listings[i].description = ds.listings[i].description.replace(" ", ", ", 1)

    def broker(ds: Dataset, i: int) -> None:
        ds.listings[i].broker_identity_id = 4242

    def tags(ds: Dataset, i: int) -> None:
        ds.images_by_listing[i] = [replace(image, tags=[("kitchen", 0.9)])
                                   for image in ds.images_by_listing[i]]

    for target, mutate in ((randoms[3], body), (randoms[5], broker), (randoms[7], tags)):
        out, asked = disturb(target, mutate)
        assert out.ledger_skipped > 0 and out.dirty > len(asked)
    calibration = replace(calibration, corpus_docs=calibration.corpus_docs + 1)
    assert disturb(None, None)[0].ledger_skipped > 0, "a re-cut voids no reject (E996)"


def test_the_neighbourhood_read_in_slices_retrieves_what_one_read_does(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """`KEY_CHUNK` bounds how many posted key sets a pass holds at once; slices of three decide
    exactly what the full read decides."""
    monkeypatch.setattr(incremental, "KEY_CHUNK", 3)
    ds, settings = _mixed_dataset(), _settings()
    calibration = _calibration(ds, settings)
    order = arrival_order(ds)
    full, narrow = _Engine(order, True), _Engine(order, False)
    while not narrow.work.exhausted():
        _ref, out, _asked = _lockstep(full, narrow, ds, settings, calibration, monkeypatch)
    assert out.dirty > 3 * incremental.KEY_CHUNK


def test_a_pass_reads_its_claim_and_the_sides_it_decides(monkeypatch: pytest.MonkeyPatch,
                                                         ) -> None:
    """Over a built store, a re-priced advert's pass reads the advert and the sides of the pairs
    it decides; the rest of its neighbourhood is retrieved from the store and never read."""
    ds = _mixed_dataset()
    settings = _settings()
    calibration = _calibration(ds, settings)
    order = arrival_order(ds)
    full, narrow = _Engine(order, True), _Engine(order, False)
    while not narrow.work.exhausted():
        _lockstep(full, narrow, ds, settings, calibration, monkeypatch)
    trigger = sorted(i for i in ds.listings if i >= 7000)[0]
    ds.listings[trigger].price = (ds.listings[trigger].price or 0) + 10_000
    ds.listings[trigger].floor = (ds.listings[trigger].floor or 0) + 1
    seen: list[tuple[int, int]] = []
    real = incremental.decide_pair

    def spy(fa, fb, *args, **kwargs):
        seen.append((fa.listing_id, fb.listing_id))
        return real(fa, fb, *args, **kwargs)

    monkeypatch.setattr(incremental, "decide_pair", spy)
    ref, out, asked = _lockstep(full, narrow, ds, settings, calibration, monkeypatch, [trigger])
    sides = {i for pair in seen[len(seen) // 2:] for i in pair}
    assert asked == {trigger} | sides | (asked - {trigger} - sides)
    assert len(asked - {trigger} - sides) <= out.reads.get("cluster", 0)
    assert out.reads["claim"] == 1 and out.reads.get("order", 0) == 0
    assert out.dirty > len(asked) and sum(ref.reads.values()) == len(ds.listings)
    assert out.to_json()["counts"]["reads"] == out.reads


# ------------------------------------------------------------------- the keys a row stands in for


def _worlds() -> list[tuple[Dataset, Settings]]:
    edges = _dataset(12)
    for step, listing_id in enumerate(sorted(edges.listings)):
        # Deciles at both ends and none at all: the broker probe's ±1 is clipped to 0..9.
        edges.listings[listing_id].price = (None if step % 4 == 0
                                            else 1_000_000.0 * (1 + step) ** 3)
    return [(_mixed_dataset(), _settings()), (quarter_grain_dataset(), QUARTER_GRAIN),
            (edges, _settings()), (_dataset(), replace(_settings(), anchor_images=1)),
            (_mixed_dataset(), replace(_settings(), content_key_town_grain=True))]


@pytest.mark.parametrize("index", range(5))
def test_a_listing_s_posted_keys_give_back_its_probe_keys(index: int) -> None:
    """Every probe in `probe_keys`' own order, `phash` too when one anchor posted it; over two
    anchors or more the same bands, in another order."""
    ds, settings = _worlds()[index]
    fps, calibration = harness.calibrated(ds, settings)
    keyer = Keyer(settings, calibration)
    shapes: set[str] = set()
    for fp in fps.values():
        truth = keyer.probe_keys(fp)
        got = keyer.probe_keys_of(keyer.index_keys(fp))
        for probe in keyer.index.probes:
            want = list(dict.fromkeys(token for name, token in truth if name == probe))
            have = [token for name, token in got if name == probe]
            bands = {incremental.band_of(token) for token in have} if probe == "phash" else ()
            if probe != "phash" or len(bands) == len(have):
                assert have == want, (fp.listing_id, probe)
            else:
                assert sorted(have) == sorted(want), (fp.listing_id, probe)
        shapes.update(probe for probe, _token in truth)
    assert shapes >= {"phash", "attr_dispo"}


def _order_world() -> tuple[Dataset, Settings, int, int]:
    """D (100) posts two anchors, A and B. A's bands also sit on 201 and 202, B's on 301 and
    302, and T (400) arrives later with A's photograph. One candidate a listing: in D's true
    order (A first) it retrieves 201; read in its posted order (B's band 0 sorts first) it
    would retrieve 301."""
    settings = replace(_settings(), max_candidates_per_listing=1)
    a = 9 | (1 << 16) | (2 << 32) | (3 << 48)
    b = 10 | (5 << 16) | (6 << 32) | (7 << 48)
    gallery = {100: [a, b], 201: [a], 202: [a], 301: [b], 302: [b], 400: [a]}
    rnd = random.Random(5)
    listings, images = {}, {}
    for step, (listing_id, hashes) in enumerate(sorted(gallery.items())):
        listings[listing_id] = _listing(
            listing_id, description=" ".join(rnd.choice(WORDS) for _ in range(40)),
            broker_key=f"o{listing_id}", price=2_000_000.0 + step * 300_000,
            first_seen_at=f"2026-0{1 + (listing_id == 400)}-{step + 1:02d}T08:00:00+00:00",
            location=Location(obec_kod=554782, cast_obce_kod=490245,
                              street_key=f"u{listing_id}", house_number_cp=str(listing_id),
                              lat=50.1, lon=14.4, ruian_adm_kod=listing_id))
        images[listing_id] = [Image(listing_id=listing_id, image_id=listing_id * 10 + seq,
                                    seq=seq, phash=phash, pop=1)
                              for seq, phash in enumerate(hashes)]
    return Dataset(meta=Meta(), listings=listings, images_by_listing=images), settings, 100, 400


def test_a_cap_that_binds_inside_a_loose_phash_probe_reads_the_listing(
        monkeypatch: pytest.MonkeyPatch) -> None:
    ds, settings, d, trigger = _order_world()
    fps, calibration = harness.calibrated(ds, settings)
    keyer = Keyer(settings, calibration)
    store = MemoryStore()
    for listing_id, fp in fps.items():
        store.put_listing(listing_id, incremental.FpRow(guard_row(fp), "", "", "", True),
                          sorted(set(keyer.index_keys(fp))))
    guards = {i: guard_row(fp) for i, fp in fps.items()}
    truth = retrieve(fps[d], keyer, store, guards, settings, {})
    posted = keyer.index_keys(fps[d])
    assert set(truth) == {201}
    assert set(_fill(d, guards[d], keyer.probe_keys_of(posted), keyer, store, guards, settings,
                     {}) or {}) == {301}, "the posted order would retrieve another listing"
    assert retrieve_posted(guards[d], posted, keyer, store, guards, settings, {}) is None
    for listing_id in set(fps) - {d}:
        assert retrieve_posted(guards[listing_id], keyer.index_keys(fps[listing_id]), keyer,
                               store, guards, settings, {}) == retrieve(
            fps[listing_id], keyer, store, guards, settings, {}), "one anchor is in order"

    order = [i for i in arrival_order(ds) if i != trigger]
    full, narrow = _Engine(order, True), _Engine(order, False)
    while not narrow.work.exhausted():
        _lockstep(full, narrow, ds, settings, calibration, monkeypatch)
    _ref, out, asked = _lockstep(full, narrow, ds, settings, calibration, monkeypatch,
                                 [trigger])
    assert out.reads.get("order") == 1 and d in asked


# ------------------------------------------------------------- the freshness rule (E960, #1818)


def _groups(db: FakePg) -> list[set[int]]:
    groups: dict[int, set[int]] = {}
    for gen, key, member in db.cluster_members:
        if gen == GEN:
            groups.setdefault(key, set()).add(member)
    return list(groups.values())


def test_a_healed_storey_s_merge_waits_for_its_re_claim_and_is_dropped(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The review's probe: twins 3000/3001 merge on K-R; 3001's storey is healed 3 -> 7 with no
    feed claiming it, and an unrelated flat arrives in the same quarter. The pass reads 3001 as
    its row stored it, so the merge stands — on facts the store no longer holds. The reconcile
    therefore applies no merge whose moving members were refreshed more than
    FRESH_DECISION_HOURS ago: both twins are named stale, the next pass re-claims them
    (`redecide`), the floor gap of four vetoes the pair and the group is gone."""
    from autodedup import reconcile

    ds, settings = _mixed_dataset(), _settings()
    calibration = _calibration(ds, settings)
    narrow = _Engine(arrival_order(ds), False)
    while not narrow.work.exhausted():
        narrow.run(ds, settings, calibration, monkeypatch)
    lo, hi = 3000, 3001
    assert narrow.db.pairs[(GEN, lo, hi)]["zone"] == "merge"
    assert any({lo, hi} <= members for members in _groups(narrow.db))
    ds.listings[hi].floor = (ds.listings[lo].floor or 3) + 4
    arrival = 3500
    ds.listings[arrival] = _listing(arrival, area_m2=ds.listings[lo].area_m2,
                                    description="Uplne jiny popis bytu " * 12,
                                    first_seen_at="2026-09-01T08:00:00+00:00")
    ds.images_by_listing[arrival] = [Image(listing_id=arrival, image_id=arrival * 10 + seq,
                                           seq=seq, phash=123_456_789 + seq * 7_919, pop=1)
                                     for seq in range(3)]
    narrow.run(ds, settings, calibration, monkeypatch, [arrival])
    assert narrow.db.pairs[(GEN, lo, hi)]["zone"] == "merge", "read as its row stored it"

    narrow.db.now += timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    stale = reconcile.stale_members(narrow.db, GEN, [lo, hi],
                                    fresh_hours=reconcile.FRESH_DECISION_HOURS,
                                    engine_since=None)
    assert stale == {lo, hi}, "the reconcile holds the group and hands both twins on"
    narrow.run(ds, settings, calibration, monkeypatch, sorted(stale), redecide=True)
    row = narrow.db.pairs.get((GEN, lo, hi))
    assert row is None or row["zone"] != "merge", "re-decided on the healed storey"
    assert not any({lo, hi} <= members for members in _groups(narrow.db))
    assert not reconcile.stale_members(narrow.db, GEN, [lo, hi],
                                       fresh_hours=reconcile.FRESH_DECISION_HOURS,
                                       engine_since=None), "both refreshed now"


def _open_scope(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """An apply scope that admits merges, with the reconcile itself stubbed (the FakePg serves
    the store, not the apply path): the lane re-claims only for a reconcile that will run."""
    from autodedup import apply, reconcile

    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(reconcile, "read_scope", lambda conn: (apply.Scope(), None))

    def stub(conn, generation, touched, **kwargs):
        seen.append(kwargs)
        return {"counts": {}}

    monkeypatch.setattr(reconcile, "run", stub)
    return seen


def test_the_next_pass_re_claims_what_the_reconcile_handed_it(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The members a waiting group names (`rt_redecide:<generation>`) are claimed by the next
    pass as `stale` with `redecide`, only while they are still stale, and refreshed."""
    from autodedup import incremental_lane, reconcile
    from tests.autodedup.test_reject_ledger import _seeded_reject_world

    world = _seeded_reject_world(tmp_path)
    _open_scope(monkeypatch)
    assert not incremental_lane.run_incremental(lambda: world)["aborted"]
    target, fresh = 4006, 4007
    world.rt_fp[(GEN, target)]["updated_at"] = world.now - timedelta(
        hours=reconcile.FRESH_DECISION_HOURS + 1)
    world.settings[reconcile.redecide_key(GEN)] = [[target, fresh]]
    engine = world.settings[incremental_lane.engine_key(GEN)]
    assert engine["digest"] and engine["since"], "the lane records its engine and since when"
    # The fake's clock is a fixed day in September; the engine has run since before it.
    engine["since"] = (world.now - timedelta(days=1)).isoformat()
    out = incremental_lane.run_incremental(lambda: world)
    assert out["feeds"].get("stale") == 1, "the stale one only"
    assert out["evidence"]["stale_claimed"] == 1
    assert world.rt_fp[(GEN, target)]["updated_at"] == world.now, "refreshed"
    assert out["counts"]["redecided"] >= 1


def _queued_one_advert_groups(world: FakePg) -> list[int]:
    """Every advert of the world handed on as a group of its own, the last id waiting longest."""
    from autodedup import reconcile

    ids = sorted(i for _g, i in world.rt_fp)
    for hours, listing_id in enumerate(ids, start=13):
        world.rt_fp[(GEN, listing_id)]["updated_at"] = world.now - timedelta(hours=hours)
    world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
    return ids


def test_the_re_claim_has_its_own_floor_whatever_the_share(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pass the clock cut to one advert (a share of 1) still re-claims up to `STALE_FLOOR`
    adverts of the groups handed on, whole groups, oldest wait first."""
    from autodedup import incremental_lane, reconcile

    world = _seeded_reject_world_for_floor(tmp_path)
    _open_scope(monkeypatch)
    ids = _queued_one_advert_groups(world)
    world.settings[incremental_lane.pass_rate_key(GEN)] = 1e-6
    out = incremental_lane.run_incremental(lambda: world)
    assert out["claim_bound"]["bound_by"] == "time"
    share = max(1, out["claim_bound"]["limit"] // 5)
    assert share < len(ids) <= reconcile.STALE_FLOOR
    assert out["feeds"].get("stale") == len(ids) == out["evidence"]["stale_claimed"]
    assert out["claim_bound"]["stale"] == len(ids), "on top of the limit (E971)"
    assert reconcile.claims([[4007], [4005], [4006]], {
        i: reconcile.Refresh(at, True, 0, 0) for i, at in ((4005, 1), (4006, 2), (4007, 3))
    }, 2) == [4005, 4006], (
        "oldest wait first, whole groups, up to the budget")


def test_the_claim_cap_a_death_halves_bounds_the_re_claims_too(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The E971 review: the re-claims are most of a pass (200 beside the feeds' ~30), so the cap
    a death halves (E948) bounds them as it bounds the feeds' limit. Else every death walked
    only the feeds' share down to the floor while the 200 that grew the pass stayed, and the
    lane died every third pass. Whole groups in `reconcile._rank`'s order; only those are
    stamped tried."""
    from autodedup import incremental_lane, reconcile

    world = _seeded_reject_world_for_floor(tmp_path)
    _open_scope(monkeypatch)
    ids = _queued_one_advert_groups(world)
    ages = reconcile.refreshed(world, GEN, ids, fresh_hours=reconcile.FRESH_DECISION_HOURS,
                               engine_since=None, towns=())
    first = reconcile.claims([[i] for i in ids], ages, 3)
    assert len(first) == 3
    monkeypatch.setattr(incremental_lane, "CLAIM_CAP_FLOOR", 1)
    world.settings[incremental_lane.claim_cap_key(GEN)] = {"cap": 3, "reason": "test"}
    out = incremental_lane.run_incremental(lambda: world)
    assert not out["aborted"] and len(ids) > 3
    assert out["feeds"].get("stale") == 3 == out["evidence"]["stale_claimed"]
    assert out["evidence"]["stale_budget"] == 3 == out["claim_bound"]["cap"]
    assert set(world.settings[reconcile.tried_key(GEN)]) == {str(i) for i in first}
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": reconcile.STALE_FLOOR}, (
        "the stored budget stays whole: the cap, not the record, holds the death's lesson")


def _built_world(path):
    from autodedup import incremental_lane
    from tests.autodedup.test_reject_ledger import _seeded_reject_world

    world = _seeded_reject_world(path)
    for _ in range(4):
        incremental_lane.run_incremental(lambda: world)
    return world


def _arrive(world: FakePg, listing_id: int = 4100) -> None:
    from tests.autodedup import lane_world

    lane_world._listing_row(world, listing_id, "sreality", [123_456_789, 987_654_321])
    world.listings[listing_id]["first_seen_at"] = world.now - timedelta(hours=1)


def test_a_queued_backlog_that_cannot_fit_never_keeps_an_arrival_from_committing(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of #1822's probe: nine adverts queued as two stale groups whose re-claim
    exceeds the pair budget an arrival alone fits. The re-claim rides the pass's FIRST attempt
    only, so the refused attempt's retry is the normal feeds alone and the arrival commits. An
    offer of two groups refused whole names neither (E1005): none is stamped, and the next pass
    offers the head again while its arrivals still commit."""
    from autodedup import incremental_lane, reconcile

    monkeypatch.setattr(incremental_lane.SqlWork, "_evidence_feed", lambda self, *a, **k: [])
    _open_scope(monkeypatch)
    alone = _built_world(tmp_path / "alone")
    _arrive(alone)
    out = incremental_lane.run_incremental(lambda: alone)
    assert not out["aborted"] and (GEN, 4100) in alone.rt_fp
    budget = int(out["counts"]["pairs_to_decide"])

    queued = _built_world(tmp_path / "queued")
    ids = sorted(i for (_g, i) in queued.rt_fp)
    for row in queued.rt_fp.values():
        row["updated_at"] = queued.now - timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    queued.settings[reconcile.redecide_key(GEN)] = [ids[:4], ids[4:]]
    _arrive(queued)
    monkeypatch.setattr(incremental_lane, "PASS_LIMITS",
                        replace(incremental_lane.PASS_LIMITS, max_pairs=budget))
    out = incremental_lane.run_incremental(lambda: queued)
    assert not out["aborted"], "the retry is the normal feeds alone (E75)"
    assert out["counts"]["attempts"] >= 2
    assert out["counts"]["pairs_to_decide_by_attempt"][0] > budget
    assert (GEN, 4100) in queued.rt_fp, "the arrival is decided and stored"
    assert out["evidence"]["stale_claimed"] == 0, "the committed attempt re-claimed none"
    assert reconcile.tried_key(GEN) not in queued.settings
    again = incremental_lane.run_incremental(lambda: queued)
    assert not again["aborted"] and again["counts"]["attempts"] == 2
    assert again["reclaims_refused"] == 9, "offered again, and the feeds commit again"


def test_a_pass_that_dies_with_re_claims_pauses_them_once_and_halves_them(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The re-claim's budget is kept like the rate (E941): a pass carrying re-claims that dies
    (here its deadline) leaves its count in flight; the next pass offers none and halves the
    budget, the one after offers the half, and a pass that commits with its re-claims and half
    the clock's pairs to spare (E1005) makes the budget whole again. Here the budget starts at
    four so the nine-advert world shows it."""
    from autodedup import incremental_lane, reconcile
    from autodedup.incremental import PassDeadline

    monkeypatch.setattr(incremental_lane.SqlWork, "_evidence_feed", lambda self, *a, **k: [])
    _open_scope(monkeypatch)
    world = _built_world(tmp_path)
    ids = sorted(i for (_g, i) in world.rt_fp)
    for row in world.rt_fp.values():
        row["updated_at"] = world.now - timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
    world.settings[reconcile.budget_key(GEN)] = {"budget": 4}
    real = incremental_lane.run_pass_bounded

    def deadline(*args, **kwargs):
        raise PassDeadline("the pass ran past its deadline")

    monkeypatch.setattr(incremental_lane, "run_pass_bounded", deadline)
    died = incremental_lane.run_incremental(lambda: world)
    assert died["aborted"] == "deadline"
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 4, "inflight": 4}
    monkeypatch.setattr(incremental_lane, "run_pass_bounded", real)

    paused = incremental_lane.run_incremental(lambda: world)
    assert not paused["aborted"] and not paused["feeds"].get("stale"), "none after a death"
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 2}

    halved = incremental_lane.run_incremental(lambda: world)
    assert not halved["aborted"] and halved["feeds"].get("stale") == 2
    assert halved["evidence"]["stale_budget"] == 2
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": reconcile.STALE_FLOOR}, (
        "committed with its re-claims and room: whole again")
    whole = incremental_lane.run_incremental(lambda: world)
    assert whole["feeds"].get("stale") == len(ids) - 6, "the rest, untried, at the full budget"


def _queued_world(path, monkeypatch: pytest.MonkeyPatch):
    """A built world with every advert stale and handed on as two groups, and one arrival."""
    from autodedup import incremental_lane, reconcile

    monkeypatch.setattr(incremental_lane.SqlWork, "_evidence_feed", lambda self, *a, **k: [])
    _open_scope(monkeypatch)
    world = _built_world(path)
    ids = sorted(i for (_g, i) in world.rt_fp)
    for row in world.rt_fp.values():
        row["updated_at"] = world.now - timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    world.settings[reconcile.redecide_key(GEN)] = [ids[:4], ids[4:]]
    _arrive(world)
    return world, ids


def _refuse_the_re_claims(monkeypatch: pytest.MonkeyPatch, when=lambda work: True):
    """The clock's pair budget refuses the attempt that carries re-claims, whatever its pairs,
    while `RECLAIM_PAIRS` stays above what the feeds alone decide. Returns the undo."""
    from autodedup import incremental_lane

    real = incremental_lane.run_pass_bounded

    def clock(store, facts, work, *args, **kwargs):
        if kwargs.get("attempts") == 1 and when(work):
            kwargs["limits"] = replace(kwargs["limits"], max_pairs=-1)
        return real(store, facts, work, *args, **kwargs)

    monkeypatch.setattr(incremental_lane, "run_pass_bounded", clock)
    return lambda: monkeypatch.setattr(incremental_lane, "run_pass_bounded", real)


def test_re_claims_over_the_clocks_pairs_stay_off_the_pass_and_its_feeds_commit_whole(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: a pass whose claim with its re-claims is over `RECLAIM_PAIRS` is refused before a
    write and runs again as its feeds alone, at the SAME limit and under the pass's own budget.
    The refusal halves no rate and writes no hold, and the pass measures its rate over the
    feeds' own seconds, held: it may lower the rate and never raises it. An offer of two groups
    stamps neither and the next pass is offered half as many."""
    from autodedup import incremental_lane, reconcile

    measured = []
    monkeypatch.setattr(incremental_lane, "_measure_rate", lambda *a, **k: (
        measured.append((a[0], a[1], k.get("held"))), (0.5, False))[1])
    alone, _ids = _queued_world(tmp_path / "alone", monkeypatch)
    del alone.settings[reconcile.redecide_key(GEN)]
    measured.clear()
    alone.settings[incremental_lane.pass_rate_key(GEN)] = 0.1
    feeds = incremental_lane.run_incremental(lambda: alone)
    assert not feeds["aborted"] and feeds["reclaims_refused"] == 0
    assert len(measured) == 1 and alone.settings[incremental_lane.pass_rate_key(GEN)] == 0.5, (
        "the same feeds, never refused, measure their rate")
    fits = int(feeds["counts"]["pairs_to_decide"])

    world, ids = _queued_world(tmp_path / "queued", monkeypatch)
    world.settings[reconcile.budget_key(GEN)] = {"budget": 9}
    world.settings[incremental_lane.pass_rate_key(GEN)] = 0.1
    measured.clear()
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", fits + 1)
    spent = []
    clock = incremental_lane._pass_in_the_clock
    monkeypatch.setattr(incremental_lane, "_pass_in_the_clock", lambda store, facts, work, *a, **k: (
        spent.append(work), clock(store, facts, work, *a, **k))[1])
    out = incremental_lane.run_incremental(lambda: world)
    assert not out["aborted"] and (GEN, 4100) in world.rt_fp, "the arrival is decided"
    assert out["counts"]["attempts"] == 2
    assert out["counts"]["pairs_to_decide_by_attempt"][0] > fits + 1
    assert out["counts"]["pairs_to_decide_by_attempt"][1] == fits, "the feeds, not a quarter"
    assert out["claim_bound"]["limit"] == feeds["claim_bound"]["limit"]
    assert out["claim_bound"]["max_pairs"] == 150_000
    assert out["reclaims_refused"] == 9 and out["evidence"]["stale_claimed"] == 0
    assert reconcile.tried_key(GEN) not in world.settings, "two groups refused whole: no stamp"
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 4}, "half, as after a death"
    assert not world.settings.get(incremental_lane.ramp_hold_key(GEN)) and out["ramp_hold"] == 0
    assert len(measured) == 1 and measured[0][2] is True, "measured, and never raised"
    assert spent[0].refused_s > 0 and measured[0][1] > 0, (
        "the refused attempt's seconds are on record and come off the measurement")


def test_a_pass_with_no_re_claims_is_never_under_the_re_claims_pair_budget(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005's floor: `RECLAIM_PAIRS` bounds a pass only while it carries re-claims. Feeds whose
    own neighbourhood is over it run under the 150k budget and the deadline, as before, so no
    refusal can repeat for ever on a claim that cannot shrink."""
    from autodedup import incremental_lane, reconcile

    world, _ids = _queued_world(tmp_path, monkeypatch)
    del world.settings[reconcile.redecide_key(GEN)]
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", -1)
    out = incremental_lane.run_incremental(lambda: world)
    assert not out["aborted"] and out["counts"]["attempts"] == 1
    assert (GEN, 4100) in world.rt_fp and out["reclaims_refused"] == 0


def test_refused_re_claims_come_back_smaller_and_commit(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: nothing is refused for ever. Each refusal halves the next offer and stamps no
    group until the offer is one group alone; that group waits `TRIED_BACKOFF_HOURS` and the
    next one is offered. An offer that fits rides; a commit with half the clock's pairs to spare
    makes the budget whole again, and one without that room keeps the offer."""
    from autodedup import incremental_lane, reconcile

    world, ids = _queued_world(tmp_path, monkeypatch)
    world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
    world.settings[reconcile.budget_key(GEN)] = {"budget": 4}
    undo = _refuse_the_re_claims(monkeypatch)
    offered, stamped = [], []
    for _ in range(4):
        out = incremental_lane.run_incremental(lambda: world)
        assert not out["aborted"], "the feeds commit every time"
        offered.append(out["reclaims_refused"])
        stamped.append(len(world.settings.get(reconcile.tried_key(GEN)) or {}))
    assert offered == [4, 2, 1, 1], "halved to one advert, never to none"
    assert stamped == [0, 0, 1, 2], "only a group refused alone is stamped"
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 1}

    world.settings[reconcile.tried_key(GEN)] = {}
    tight = incremental_lane.run_incremental(lambda: world)
    assert tight["reclaims_refused"] == 1 and tight["counts"]["attempts"] == 2
    fits = tight["counts"]["pairs_to_decide_by_attempt"][0]
    world.settings[reconcile.tried_key(GEN)] = {}
    undo()
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", fits)
    kept = incremental_lane.run_incremental(lambda: world)
    assert not kept["aborted"] and kept["counts"]["attempts"] == 1
    assert kept["feeds"].get("stale") == 1 and kept["reclaims_refused"] == 0
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 1}, (
        "it fitted with no room for twice as many: the offer is kept")

    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", 30_000)
    rode = incremental_lane.run_incremental(lambda: world)
    assert not rode["aborted"] and rode["feeds"].get("stale") == 1
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": reconcile.STALE_FLOOR}, (
        "a commit with room: whole again, as after a death")
    rest = incremental_lane.run_incremental(lambda: world)
    assert rest["feeds"].get("stale") == len(ids) - 2 and rest["reclaims_refused"] == 0


def test_one_group_that_never_fits_does_not_hold_the_groups_beside_it(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: the pair budget judges an offer whole. A group that alone is over it is found by
    halving: refused beside others (no stamp), then refused alone and stamped, it alone; the
    groups that were offered beside it ride the next passes."""
    from autodedup import incremental_lane, reconcile

    world, ids = _queued_world(tmp_path, monkeypatch)
    groups = [[i] for i in ids]
    world.settings[reconcile.redecide_key(GEN)] = groups
    world.settings[reconcile.budget_key(GEN)] = {"budget": 4}
    ages = reconcile.refreshed(world, GEN, ids, fresh_hours=reconcile.FRESH_DECISION_HOURS,
                               engine_since=None, towns=())
    head = reconcile.claims(groups, ages, 4)
    big = head[0]
    _refuse_the_re_claims(monkeypatch, lambda work: big in work.stale_claims)
    refused = [incremental_lane.run_incremental(lambda: world)["reclaims_refused"]
               for _ in range(3)]
    assert refused == [4, 2, 1]
    assert set(world.settings[reconcile.tried_key(GEN)]) == {str(big)}, "it alone waits"
    rode = [incremental_lane.run_incremental(lambda: world) for _ in range(2)]
    assert [out["reclaims_refused"] for out in rode] == [0, 0]
    assert [out["feeds"].get("stale") for out in rode] == [1, len(ids) - 2]
    assert all(world.rt_fp[(GEN, i)]["updated_at"] == world.now for i in head[1:4]), (
        "the three offered beside it are refreshed two passes later")
    assert world.rt_fp[(GEN, big)]["updated_at"] != world.now


def test_feeds_that_alone_fill_the_clocks_pairs_cost_the_re_claims_nothing(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: when the feeds alone decide `RECLAIM_PAIRS` or more, the refusal says nothing of
    the re-claims at any count: the offer is not halved and no group is stamped, not even one
    offered alone, so the queue stands as it was for the pass whose feeds are lighter."""
    from autodedup import incremental_lane, reconcile

    world, ids = _queued_world(tmp_path, monkeypatch)
    world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", -1)
    for budget in (4, 1):
        world.settings[reconcile.budget_key(GEN)] = {"budget": budget}
        out = incremental_lane.run_incremental(lambda: world)
        assert not out["aborted"] and out["reclaims_refused"] == budget
        assert world.settings[reconcile.budget_key(GEN)] == {"budget": budget}, "not halved"
        assert reconcile.tried_key(GEN) not in world.settings, "no group waits for the feeds"


def test_a_raise_after_a_refusal_stamps_no_group_of_an_offer_refused_whole(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: the feeds' own run raising after the re-claims were refused stamps as the other
    endings do: an offer of several groups none (E973's raise stamped them all), one group
    refused alone that group."""
    from autodedup import incremental_lane, reconcile

    for name, budget, stamps in (("several", 4, 0), ("alone", 1, 1)):
        world, ids = _queued_world(tmp_path / name, monkeypatch)
        world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
        world.settings[reconcile.budget_key(GEN)] = {"budget": budget}
        real = incremental_lane.run_pass_bounded

        def breaks(*args, _real=real, **kwargs):
            if kwargs.get("attempts") == 1:
                kwargs["limits"] = replace(kwargs["limits"], max_pairs=-1)
                return _real(*args, **kwargs)
            raise RuntimeError("canceling statement due to statement timeout")

        monkeypatch.setattr(incremental_lane, "run_pass_bounded", breaks)
        with pytest.raises(RuntimeError):
            incremental_lane.run_incremental(lambda w=world: w)
        monkeypatch.setattr(incremental_lane, "run_pass_bounded", real)
        assert len(world.settings.get(reconcile.tried_key(GEN)) or {}) == stamps, name


def test_a_deadline_after_a_refusal_is_a_death_that_says_what_was_refused(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005: the refused attempt and the feeds' own run share the pass's one deadline. When
    the second runs past it the pass is a deadline abort like any other (the half of the rate,
    the hold, the re-claims' count in flight), its heartbeat says the re-claims were refused,
    and the offer of several groups it never ran stamps none."""
    from autodedup import incremental_lane, reconcile
    from autodedup.incremental import PassDeadline

    world, _ids = _queued_world(tmp_path, monkeypatch)
    world.settings[reconcile.budget_key(GEN)] = {"budget": 9}
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", -1)
    real = incremental_lane.run_pass_bounded

    def cut(*args, **kwargs):
        if kwargs.get("attempts") == 1:
            return real(*args, **kwargs)
        raise PassDeadline("the pass ran past its deadline")

    monkeypatch.setattr(incremental_lane, "run_pass_bounded", cut)
    rate = float(world.settings[incremental_lane.pass_rate_key(GEN)])
    out = incremental_lane.run_incremental(lambda: world)
    assert out["aborted"] == "deadline" and out["reclaims_refused"] == 9
    assert out["ramp_hold"] == incremental_lane.RAMP_HOLD_COMMITS
    assert world.settings[incremental_lane.pass_rate_key(GEN)] == round(rate / 2.0, 6)
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 9, "inflight": 9}
    assert reconcile.tried_key(GEN) not in world.settings
    assert (GEN, 4100) not in world.rt_fp, "rolled back"


def test_a_build_pass_carries_its_re_claims_under_the_pass_budget_alone(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1005 is not a build's: there the re-claims sit inside the claim (E964) and the claim is
    sized for three quarters of the deadline, so no attempt is spent on a refusal. None of
    E1005 runs in a build: its commit makes the budget whole whatever the pass decided, its
    groups are stamped, and a refusal by the pass budget leaves the offer as it stood."""
    from autodedup import incremental_lane, reconcile
    from autodedup.incremental import bootstrap_key

    world, ids = _queued_world(tmp_path / "commits", monkeypatch)
    world.settings[bootstrap_key(GEN)] = True
    world.settings[reconcile.budget_key(GEN)] = {"budget": 9}
    monkeypatch.setattr(incremental_lane, "RECLAIM_PAIRS", -1)
    out = incremental_lane.run_incremental(lambda: world)
    assert out["bootstrap"]["active"] is True and not out["aborted"]
    assert out["counts"]["attempts"] == 1 and out["reclaims_refused"] == 0
    assert out["feeds"].get("stale") == len(ids) == out["evidence"]["stale_claimed"]
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": reconcile.STALE_FLOOR}
    assert len(world.settings[reconcile.tried_key(GEN)]) == 2

    world, ids = _queued_world(tmp_path / "refused", monkeypatch)
    world.settings[bootstrap_key(GEN)] = True
    world.settings[reconcile.budget_key(GEN)] = {"budget": 9}
    monkeypatch.setattr(incremental_lane, "PASS_LIMITS",
                        replace(incremental_lane.PASS_LIMITS, max_pairs=-1))
    out = incremental_lane.run_incremental(lambda: world)
    assert out["aborted"] == "pair_budget" and out["reclaims_refused"] == 0
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 9}, "it stands, as before"
    assert len(world.settings[reconcile.tried_key(GEN)]) == 2, "stamped, as before (E973)"


class _Killed(BaseException):
    """What the system does to a pass (a deploy's SIGKILL, the OOM killer): no handler runs."""


@pytest.mark.parametrize("ending, stamped", [
    ("committed", True), ("refused", False), ("deadline", True), ("raised", True),
    ("shutdown", False), ("raised_in_shutdown", False), ("lease_lost", False),
    ("killed", False)])
def test_a_pass_stamps_its_re_claims_tried_only_once_it_ends_on_its_own_terms(
        ending: str, stamped: bool, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E973: the back-off stamps were written AHEAD of the pass, so the passes a train of eight
    deploys rolled back on 2026-10-20 locked 134 groups (616 owed adverts, the head of the
    queue) out for 6 h with none of their members refreshed. A pass now stamps the groups it
    re-claimed once it ends on its own terms: committed, cut by its deadline or broken by a
    raise (E960: such a re-claim must not hold the head). An offer of several groups the pair
    budget refused names none of them, so it stamps none and halves the next offer (E1005). A pass
    the worker's shutdown stopped (at a checkpoint, or by cancelling its statement), whose
    lease was lost or that the system killed stamps nothing; its count in flight still
    pauses the next pass's re-claim and halves the one after (E941), whose head is then the
    same groups, not an offer at once."""
    from autodedup import incremental_lane, reconcile, rt_lease
    from autodedup.incremental import PassDeadline, PassStopped

    monkeypatch.setattr(incremental_lane.SqlWork, "_evidence_feed", lambda self, *a, **k: [])
    _open_scope(monkeypatch)
    world = _built_world(tmp_path)
    ids = sorted(i for (_g, i) in world.rt_fp)
    for row in world.rt_fp.values():
        row["updated_at"] = world.now - timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    world.settings[reconcile.redecide_key(GEN)] = [[i] for i in ids]
    world.settings[reconcile.budget_key(GEN)] = {"budget": 4}
    ages = reconcile.refreshed(world, GEN, ids, fresh_hours=reconcile.FRESH_DECISION_HOURS,
                               engine_since=None, towns=())
    taken = reconcile.claims([[i] for i in ids], ages, 4)
    assert len(taken) == 4
    real = incremental_lane.run_pass_bounded
    limits = incremental_lane.PASS_LIMITS
    stop = {"now": False}
    seen: dict[str, Any] = {}
    if ending == "refused":
        monkeypatch.setattr(incremental_lane, "PASS_LIMITS",
                            replace(incremental_lane.PASS_LIMITS, max_pairs=-1))

    def ends(*args, **kwargs):
        seen["tried"] = world.settings.get(reconcile.tried_key(GEN))
        if ending in ("committed", "refused"):
            return real(*args, **kwargs)
        if ending in ("shutdown", "raised_in_shutdown"):
            stop["now"] = True
        raise {"deadline": PassDeadline("the pass ran past its deadline"),
               "raised": RuntimeError("canceling statement due to statement timeout"),
               "shutdown": PassStopped("the worker is shutting down"),
               "raised_in_shutdown": RuntimeError("canceling statement due to user request"),
               "lease_lost": rt_lease.LeaseLost("gone"),
               "killed": _Killed()}[ending]

    monkeypatch.setattr(incremental_lane, "run_pass_bounded", ends)
    if ending in ("raised", "raised_in_shutdown", "killed"):
        with pytest.raises((RuntimeError, _Killed)):
            incremental_lane.run_incremental(lambda: world, stopping=lambda: stop["now"])
    else:
        incremental_lane.run_incremental(lambda: world, stopping=lambda: stop["now"])

    assert seen["tried"] is None, "nothing is stamped before the pass"
    if stamped:
        assert set(world.settings[reconcile.tried_key(GEN)]) == {str(i) for i in taken}
    else:
        assert reconcile.tried_key(GEN) not in world.settings, "the same groups lead again"
    budget = world.settings[reconcile.budget_key(GEN)]
    assert budget == ({"budget": reconcile.STALE_FLOOR} if ending == "committed" else
                      {"budget": 2} if ending == "refused" else {"budget": 4, "inflight": 4}), (
        "E1005: a refusal halves the next offer")
    if stamped:
        return
    monkeypatch.setattr(incremental_lane, "run_pass_bounded", real)
    if ending == "refused":
        monkeypatch.setattr(incremental_lane, "PASS_LIMITS", limits)
        again = incremental_lane.run_incremental(lambda: world)
        assert again["feeds"].get("stale") == 2 and again["reclaims_refused"] == 0
        assert set(world.settings[reconcile.tried_key(GEN)]) == {str(i) for i in taken[:2]}, (
            "the same groups lead at once, at half the count")
        return
    world.lease.clear()  # a lost lease or a kill: its TTL has run out
    paused = incremental_lane.run_incremental(lambda: world)
    assert not paused["aborted"] and not paused["feeds"].get("stale"), "paused, not at once"
    assert world.settings[reconcile.budget_key(GEN)] == {"budget": 2}
    again = incremental_lane.run_incremental(lambda: world)
    assert again["feeds"].get("stale") == 2
    assert set(world.settings[reconcile.tried_key(GEN)]) == {str(i) for i in taken[:2]}, (
        "the same groups lead, at half the budget")


def test_the_re_claim_waits_while_no_merge_can_follow_it(
        tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No re-claim while the apply scope is closed (the reconcile then also empties the queue)."""
    from autodedup import incremental_lane, reconcile

    world = _built_world(tmp_path)
    ids = sorted(i for (_g, i) in world.rt_fp)
    for row in world.rt_fp.values():
        row["updated_at"] = world.now - timedelta(hours=reconcile.FRESH_DECISION_HOURS + 1)
    world.settings[reconcile.redecide_key(GEN)] = [ids[:4], ids[4:]]
    out = incremental_lane.run_incremental(lambda: world)
    assert not out["feeds"].get("stale")
    assert reconcile.tried_key(GEN) not in world.settings, "nothing stamped tried"
    assert out["reconcile"]["skipped"] == "scope_closed"
    assert world.settings[reconcile.redecide_key(GEN)] == [], "the queue goes with it"


def _seeded_reject_world_for_floor(tmp_path):
    from autodedup import incremental_lane
    from tests.autodedup.test_reject_ledger import _seeded_reject_world

    world = _seeded_reject_world(tmp_path)
    assert not incremental_lane.run_incremental(lambda: world)["aborted"]
    engine = world.settings[incremental_lane.engine_key(GEN)]
    engine["since"] = (world.now - timedelta(days=2)).isoformat()
    return world


# ------------------------------------------------------------- rows written before migration 604


def test_a_database_without_604_is_store_absent(tmp_path) -> None:
    """The presence check names the column, so code merged before 604 was applied skips its
    passes (`store_absent` in the worker) instead of failing each one on it."""
    from autodedup import incremental_lane
    from scraper import realtime_worker as rw
    from tests.autodedup.test_reject_ledger import _seeded_reject_world

    assert "attname = 'dd'" in S.RT_STORE_PRESENT_SQL
    world = _seeded_reject_world(tmp_path)
    world.absent_columns = {"rt_fp.dd"}
    assert rw._autodedup_store_present(world) is False
    with pytest.raises(SystemExit, match="604"):
        incremental_lane.run_incremental(lambda: world)
    world.absent_columns = set()
    assert rw._autodedup_store_present(world) is True
    out = incremental_lane.run_incremental(lambda: world)
    assert not out["aborted"] and set(out["counts"]["reads"]) <= READS


def test_a_database_without_784_is_store_absent(tmp_path) -> None:
    """As 604: code deployed before `rt_fp.cut` exists skips its passes and names 784."""
    from autodedup import incremental_lane
    from scraper import realtime_worker as rw
    from tests.autodedup.test_reject_ledger import _seeded_reject_world

    assert "attname = 'cut'" in S.RT_STORE_PRESENT_SQL
    world = _seeded_reject_world(tmp_path)
    world.absent_columns = {"rt_fp.cut"}
    assert rw._autodedup_store_present(world) is False
    with pytest.raises(SystemExit, match="784"):
        incremental_lane.run_incremental(lambda: world)
    world.absent_columns = set()
    assert rw._autodedup_store_present(world) is True
    assert not incremental_lane.run_incremental(lambda: world)["aborted"]
    assert all(row["dd"] for row in world.rt_fp.values())


def test_a_digest_written_without_a_refresh_moves_nothing_else() -> None:
    db = FakePg()
    sql = SqlStore(db, GEN, calibration_digest="c")
    twin = MemoryStore()
    for store in (sql, twin):
        store.put_listing(1, incremental.FpRow(incremental.GuardRow(1, "byt", "prodej", 50.0,
                                                                    "2+kk", 2),
                                               "f", "k", "g", True, dd="old"), [("attr", "x")])
        store.flush()
    before = dict(db.rt_fp[(GEN, 1)])
    statements = len(db.statements)
    for store in (sql, twin):
        store.put_decision_digests({1: "new", 2: "absent"})
    assert db.statements[statements:] == [S.RT_FP_DD_SQL]
    assert db.rt_fp[(GEN, 1)] == {**before, "dd": "new"} and (GEN, 2) not in db.rt_fp
    assert sql.rows([1])[1] == twin.rows([1])[1] == replace(twin.rows([1])[1], dd="new")
    assert SqlStore(db, GEN, calibration_digest="c").rows([1])[1].dd == "new"


# ------------------------------------------------------------------------- what is named


def test_a_change_no_feed_claims_is_seen_when_its_advert_is_claimed(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A neighbour is seen as its row stored it (E960): a broker identity attributed without a
    claim leaves its rejects answered from the ledger while other adverts' passes want them,
    and they are re-decided when a feed claims the advert."""
    ds = _mixed_dataset()
    settings = _settings()
    calibration = _calibration(ds, settings)
    narrow = _Engine(arrival_order(ds), False)
    while not narrow.work.exhausted():
        narrow.run(ds, settings, calibration, monkeypatch)
    randoms = sorted(i for i in ds.listings if i >= 7000)
    trigger, target = randoms[0], randoms[5]
    ledgered = {key[1:] for key in narrow.db.reject_ledger if target in key[1:]}
    assert ledgered
    seen: list[tuple[int, int]] = []
    real = incremental.decide_pair

    def spy(fa, fb, *args, **kwargs):
        seen.append(tuple(sorted((fa.listing_id, fb.listing_id))))
        return real(fa, fb, *args, **kwargs)

    monkeypatch.setattr(incremental, "decide_pair", spy)
    ds.listings[target].broker_identity_id = 4242
    ds.listings[trigger].price = (ds.listings[trigger].price or 0) + 10_000
    ds.listings[trigger].floor = (ds.listings[trigger].floor or 0) + 1
    out, _asked = narrow.run(ds, settings, calibration, monkeypatch, [trigger])
    assert out.ledger_skipped > 0
    assert not {pair for pair in seen if target in pair} - {
        pair for pair in seen if trigger in pair}, "only the claim's pairs are decided"
    assert narrow.db.rt_fp[(GEN, target)]["dd"] != decision_digest(
        ds.listings[target], ds.images(target), settings), "its row is as the lane last read it"
    seen.clear()
    ds.listings[trigger].price = (ds.listings[trigger].price or 0) + 10_000
    narrow.run(ds, settings, calibration, monkeypatch, [trigger, target])
    redecided = {pair for pair in seen if target in pair and trigger not in pair}
    assert redecided & ledgered, "claimed, its rejects are re-decided"
    assert narrow.db.rt_fp[(GEN, target)]["dd"] == decision_digest(
        ds.listings[target], ds.images(target), settings)
