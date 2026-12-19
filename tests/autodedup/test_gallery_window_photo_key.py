"""E1000: a candidate only the gallery exemption admits is seated only when a photo-hash key
also reaches it (`gallery_window_photo_key`).

Under w34 `area_veto_gallery_exempt` let through retrieval every pair of one category whose
areas sit 8-20 % apart; the real test (one price, one gallery) ran at decision time. On nine
blocks that was 288,275 more decided pairs than w31 for 858 more merge pairs, 281,799 of them
`guard:area` vetoes, and it stalled the switch of 2026-11-25. One gallery implies a shared
photo-hash key, which retrieval already holds. The basis exemption is not gated.
"""

from __future__ import annotations

import itertools
import json
import random
from dataclasses import replace
from pathlib import Path

from autodedup.dataset import Dataset, Image, Location, Meta
from autodedup import harness
from autodedup.blocking import BlockIndex, probe_priority
from autodedup.guards import (
    PHOTO_PROBE,
    gallery_window_only,
    in_exemption_window,
    photo_key_still_possible,
)
from autodedup.incremental import GuardRow, _fill
from autodedup.incremental_lane import SETTINGS_KEYS_SINCE_W31
from autodedup.settings import Settings
from tests.autodedup.test_c4c_window_sub_quota import (
    BASE_FIRST,
    BASIS,
    DIAL,
    SUBJECT,
    WINDOW_FIRST,
    _Keyer,
    _Store,
    base_ids,
    cfg,
    seated,
    window_ids,
    world,
)
from tests.autodedup.test_incremental import _listing

ROOT = Path(__file__).resolve().parents[2]
GALLERY = [0x1234_5678_9ABC_0001 + 7919 * k for k in range(4)]


def gated(cap: int, basis: dict[str, float] | None = None) -> Settings:
    return replace(cfg(cap, DIAL, basis), gallery_window_photo_key=True)


def with_gallery(ds: Dataset, *ids: int, photos: int = len(GALLERY)) -> Dataset:
    """`ds` with one gallery of `photos` photographs on each of `ids`."""
    for listing_id in ids:
        ds.images_by_listing[listing_id] = [
            Image(listing_id=listing_id, image_id=listing_id * 10 + seq, seq=seq, phash=phash,
                  pop=1) for seq, phash in enumerate(GALLERY[:photos])]
    return ds


def test_w36_is_w34_with_the_dial_and_no_other_row_turns_it_on() -> None:
    rows = {path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in (ROOT / "autodedup/settings").glob("*.json")}
    w34, w36 = rows["w34"], rows["w36"]
    assert {k for k in set(w34) | set(w36) if w34.get(k) != w36.get(k)} == {
        "gallery_window_photo_key"}
    assert w36["gallery_window_photo_key"] is True
    assert [name for name, row in rows.items() if row.get("gallery_window_photo_key")] == ["w36"]
    assert Settings().gallery_window_photo_key is False
    assert "gallery_window_photo_key" in SETTINGS_KEYS_SINCE_W31


def test_only_the_gallery_limb_is_gated() -> None:
    subject = GuardRow(SUBJECT, "byt", "prodej", 60.0, "2+kk", 3, "sreality", None)
    wide = GuardRow(WINDOW_FIRST, "byt", "prodej", 70.0, "2+kk", 3, "idnes", None)
    floor = GuardRow(WINDOW_FIRST + 1, "byt", "prodej", 68.0, "2+kk", 3, "realitymix", "floor")
    on, off = gated(60, BASIS), cfg(60, DIAL, BASIS)
    assert in_exemption_window(subject, wide, on) and in_exemption_window(subject, floor, on)
    assert gallery_window_only(subject, wide, on) and gallery_window_only(wide, subject, on)
    assert not gallery_window_only(subject, floor, on), "the basis exemption is not gated"
    assert not gallery_window_only(subject, wide, off), "off: w34"


def test_off_the_window_seats_as_w34_does() -> None:
    ds = world(base=3, window=4)
    found = seated(ds, cfg(60))
    assert set(found[SUBJECT]) == base_ids(3) | window_ids(4)


def test_a_window_candidate_no_photo_key_reaches_is_not_seated() -> None:
    """No advert of this world holds a photograph: under the dial the window is empty, the
    base candidates are untouched, and the cohort pass and both lane reads agree."""
    ds = world(base=3, window=4)
    found = seated(ds, gated(60))
    assert set(found[SUBJECT]) == base_ids(3)
    for other in window_ids(4):
        assert SUBJECT not in found[other]


def test_a_window_candidate_sharing_a_photo_key_is_seated() -> None:
    ds = with_gallery(world(base=3, window=4), SUBJECT, WINDOW_FIRST, WINDOW_FIRST + 1)
    found = seated(ds, gated(60))
    assert set(found[SUBJECT]) == base_ids(3) | {WINDOW_FIRST, WINDOW_FIRST + 1}
    assert PHOTO_PROBE in found[SUBJECT][WINDOW_FIRST]
    assert SUBJECT in found[WINDOW_FIRST] and SUBJECT not in found[WINDOW_FIRST + 2]


def test_a_basis_exempt_candidate_is_seated_without_a_photo_key() -> None:
    ds = world(base=2, window=2, realitymix=2)
    found = seated(ds, gated(60, BASIS))
    realitymix = window_ids(2, first=WINDOW_FIRST + 2)
    assert set(found[SUBJECT]) == base_ids(2) | realitymix, (
        "the realitymix floor-area candidates stay; the gallery ones wait for a photo key")


def test_candidates_no_photo_key_can_reach_take_no_place_in_the_quota() -> None:
    """Three seats (half the cap of six) and six window candidates in posting order, the two
    photo-keyed ones LAST: the others are met under the address and wait, no photo key ever
    confirms them, so they take no place in the quota and the two are seated. (Filtered only at the seating, the first three
    would have filled the quota and turned the photo-keyed ones away.)"""
    ds = with_gallery(world(base=1, window=6), SUBJECT, WINDOW_FIRST + 4, WINDOW_FIRST + 5)
    settings = gated(6)
    fps, _calibration = harness.calibrated(ds, settings)
    index = BlockIndex(settings)
    for listing_id in sorted(fps):
        index.add(fps[listing_id])
    index.finalize()
    assert set(index.candidates(fps[SUBJECT])) == base_ids(1) | {WINDOW_FIRST + 4,
                                                               WINDOW_FIRST + 5}
    found = seated(ds, settings)
    assert set(found[SUBJECT]) == base_ids(1) | {WINDOW_FIRST + 4, WINDOW_FIRST + 5}


def test_the_photo_probe_fills_before_the_probes_that_bring_the_window() -> None:
    """What the rule above rests on: every probe after the photo probe is one a photo key can
    no longer follow, and only the address probe fills before it."""
    for settings in (Settings(), replace(Settings(), attr_probe_town_grain=True)):
        probes = list(probe_priority(settings))
        assert probes.index(PHOTO_PROBE) == 1 and probes[0] == "addr"
        assert [photo_key_still_possible(probe, probes) for probe in probes] == (
            [True, True] + [False] * (len(probes) - 2))


def test_a_gallery_pair_inside_the_plain_bar_is_no_window_pair() -> None:
    """The dial reads only pairs past `area_reject_pct`: two 60 m2 flats are base candidates
    whatever their photographs."""
    listings = {SUBJECT: _listing(SUBJECT, area_m2=60.0),
                BASE_FIRST: _listing(BASE_FIRST, area_m2=62.0)}
    found = seated(Dataset(meta=Meta(), listings=listings, images_by_listing={}), gated(60))
    assert set(found[SUBJECT]) == {BASE_FIRST}


ELSEWHERE = Location(obec_kod=554782, cast_obce_kod=490245, street_key="jina",
                     house_number_cp="99", lat=50.2, lon=14.5, ruian_adm_kod=222)


def test_a_candidate_a_photo_key_confirms_keeps_the_place_it_was_met_at() -> None:
    """Cap four, so two window seats. X is met under the address and waits; the photo probe
    posts the two photo-only candidates before X. X keeps its place ahead of them, as under w34
    ({X, N1}); charged to the quota in the order the photo probe met them, N1 and N2 took it.
    One photograph each, so the photo probe's bands come from one anchor and the posted read
    knows their order."""
    x, n1, n2 = 9, 3, 4
    listings = {SUBJECT: _listing(SUBJECT, area_m2=60.0), x: _listing(x, area_m2=70.0),
                **{n: _listing(n, area_m2=70.0, location=ELSEWHERE) for n in (n1, n2)}}
    ds = with_gallery(Dataset(meta=Meta(), listings=listings, images_by_listing={}),
                      SUBJECT, x, n1, n2, photos=1)
    assert set(seated(ds, cfg(4))[SUBJECT]) == {x, n1}
    found = seated(ds, gated(4))[SUBJECT]
    assert set(found) == {x, n1}
    assert {"addr", PHOTO_PROBE} <= found[x]


def _gated_fill(keys: list[tuple[str, str]], postings: dict[tuple[str, str], list[int]],
                rows: dict[int, GuardRow], cap: int, loose: str | None) -> set[int] | None:
    probes = list(dict.fromkeys(probe for probe, _token in keys))
    found = _fill(SUBJECT, rows[SUBJECT], keys, _Keyer(probes), _Store(postings), rows,
                  gated(cap, BASIS), {}, loose=loose)
    return None if found is None else set(found)


def test_a_confirmation_inside_a_loose_photo_probe_is_order_free() -> None:
    """One window seat (cap four, three base candidates). Before the photo probe the window
    holds W, waiting, then the realitymix basis candidate R. Inside a loose photo probe, whose
    two bands came in either order, the photo key reaches W and a photo-only N. Confirmed only
    while the quota had room, W was seated in one order and R in the other, and the posted
    read did not know: a confirmation is order free, so W is seated in both."""
    w, r, n, base = 2, 3, 4, (100, 101, 102)
    rows = {SUBJECT: GuardRow(SUBJECT, "byt", "prodej", 60.0, "2+kk", 3, "sreality", None),
            w: GuardRow(w, "byt", "prodej", 70.0, "2+kk", 3, "idnes", None),
            r: GuardRow(r, "byt", "prodej", 68.0, "2+kk", 3, "realitymix", "floor"),
            n: GuardRow(n, "byt", "prodej", 70.0, "2+kk", 3, "idnes", None),
            **{b: GuardRow(b, "byt", "prodej", 60.0, "2+kk", 3, "idnes", None) for b in base}}
    postings = {("addr", "x"): [w, r, *base], ("phash", "a"): [n], ("phash", "b"): [w]}
    true_reads = set()
    for bands in ([("phash", "a"), ("phash", "b")], [("phash", "b"), ("phash", "a")]):
        keys = [("addr", "x"), *bands]
        true_read = _gated_fill(keys, postings, rows, 4, None)
        assert true_read == {*base, w}
        assert _gated_fill(keys, postings, rows, 4, "phash") in (true_read, None)
        true_reads.add(frozenset(true_read))
    assert len(true_reads) == 1


def test_the_gated_fill_is_w34_s_over_the_candidates_a_photo_key_reaches() -> None:
    """E1000's meaning, over random small worlds of base, gallery and realitymix basis
    candidates: the gated fill seats what the w34 fill seats once every gallery candidate no
    photo-hash posting reaches is taken out, and a loose photo probe read in any band order
    seats that same set or returns None. (On the first form of the rule, which charged a
    confirmation to the quota, 3,223 of 20,000 such worlds broke the first and 49 band orders
    the second.)"""
    rng = random.Random(1128)
    shapes = {"base": (60.0, "idnes", None), "gallery": (70.0, "idnes", None),
              "basis": (68.0, "realitymix", "floor")}
    settled = 0
    for _world in range(3000):
        kinds = {10 + k: rng.choice(["base", "gallery", "gallery", "basis"])
                 for k in range(rng.randint(1, 9))}
        rows = {SUBJECT: GuardRow(SUBJECT, "byt", "prodej", 60.0, "2+kk", 3, "sreality", None)}
        for listing_id, kind in kinds.items():
            area, source, basis = shapes[kind]
            rows[listing_id] = GuardRow(listing_id, "byt", "prodej", area, "2+kk", 3, source,
                                        basis)

        def posting() -> list[int]:
            ids = [i for i in kinds if rng.random() < 0.45]
            rng.shuffle(ids)
            return ids

        bands = [("phash", f"p{n}") for n in range(rng.randint(1, 3))]
        postings = {("addr", "x"): posting(), **{band: posting() for band in bands},
                    ("text", "t"): posting()}
        cap = rng.randint(1, 7)
        keyer = _Keyer(["addr", "phash", "text"])
        keys = [("addr", "x"), *bands, ("text", "t")]
        reached = {i for band in bands for i in postings[band]}
        reachable = {key: [i for i in ids if kinds[i] != "gallery" or i in reached]
                     for key, ids in postings.items()}
        true_read = _fill(SUBJECT, rows[SUBJECT], keys, keyer, _Store(postings), rows,
                          gated(cap, BASIS), {})
        assert true_read == _fill(SUBJECT, rows[SUBJECT], keys, keyer, _Store(reachable), rows,
                                  cfg(cap, DIAL, BASIS), {})
        for order in itertools.permutations(bands):
            posted = _fill(SUBJECT, rows[SUBJECT], [("addr", "x"), *order, ("text", "t")],
                           keyer, _Store(postings), rows, gated(cap, BASIS), {}, loose="phash")
            assert posted is None or posted == true_read
            settled += posted is not None
    assert settled > 100, "a loose read that always returns None proves nothing"
