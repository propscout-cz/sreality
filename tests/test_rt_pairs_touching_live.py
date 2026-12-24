"""E1007 executed: the sliced read of a neighbourhood's stored pairs returns every pair touching
the listings asked for exactly once, whichever side is asked for and whichever slices the two
sides fall in. The FakePg test re-implements the predicate in Python; here the statement's own
`= any(chunk)` / `<> all(ids)` arms run. Runs in CI's migrations job (`REQUIRED_DB`); conftest's
`cur` rolls every test back.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from autodedup import incremental_lane
from autodedup.incremental import PairRow
from autodedup.incremental_lane import SqlStore
from tests._live_property import REQUIRED_DB

pytestmark = REQUIRED_DB


def _pair(lo: int, hi: int) -> PairRow:
    return PairRow(lo=lo, hi=hi, probes=["img"], from_lo=True, from_hi=False, zone="merge",
                   score=0.9, families=["IMG"], certificate=None, veto=None, reason="model",
                   evidence={}, context={"block": "o1"}, fp_lo="d1", fp_hi="d2")


@pytest.mark.parametrize("chunk", [1, 2, 3, 500])
def test_every_pair_touching_the_listings_is_read_once_at_any_slice_size(
        cur: Any, chunk: int, monkeypatch: pytest.MonkeyPatch) -> None:
    generation = f"e1007-{uuid.uuid4()}"
    store = SqlStore(cur.connection, generation, calibration_digest="c", model_version="m")
    other = SqlStore(cur.connection, generation + "-other", calibration_digest="c",
                     model_version="m")
    # asked for: 10, 20, 30, 40. Both sides asked for (one slice or two), only `lo`, only `hi`,
    # neither; and the same pair under another generation.
    stored = [(10, 20), (10, 40), (20, 30), (30, 99), (5, 40), (7, 99)]
    store.upsert_pairs([_pair(lo, hi) for lo, hi in stored])
    other.upsert_pairs([_pair(10, 20)])
    monkeypatch.setattr(incremental_lane, "FACT_CHUNK", chunk)

    back = store.pairs_touching([40, 10, 30, 20])

    assert sorted(back) == [(5, 40), (10, 20), (10, 40), (20, 30), (30, 99)]
    calls, _seconds, rows = store.sql["RT_PAIRS_TOUCHING_SQL"]
    assert calls == -(-4 // chunk) and rows == 5, "no pair comes back from two slices"
