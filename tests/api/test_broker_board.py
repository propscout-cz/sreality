"""The broker board (api/broker_board.py) through a scripted connection: its arguments, its refusals and the Python step
(MIN_N, the Wilson rank, the order, the hydration). What the statement selects is tests/test_broker_board_live.py's."""

from __future__ import annotations

from typing import Any

import pytest

from api import broker_board as bb
from api.broker_board import BoardArgs
from api.capabilities import registry
from api.capabilities.entry import Caller
from api.capabilities.schema import portable
from api.filter_args import agenda_ids
from tests.api._script_conn import ScriptConn
from tests.api._tool_fixtures import _distinct, head, is_board
from toolkit import filter_registry as fr
from toolkit.measures import EXIT_CLEAN_SINCE, EXIT_MARGIN_DAYS, wilson_lower
from toolkit.stats_registry import MIN_N

# The board's own options, beside the registry filters (frontend/src/lib/brokerBoard.test.ts pins the same names).
OPTIONS = {"bounds", "circle", "horizon_days", "sort", "min_properties", "limit", "firm_ids", "broker_id"}


def _row(broker: int, properties: int, exited: int, not_exited: int, unknown: int = 0,
         prices: tuple[int, int, float | None, float | None] = (0, 0, None, None), **totals: Any) -> dict:
    priced, repriced, mean, mean_repriced = prices
    return {**head(**totals), "broker_id": broker, "properties": properties, "exited": exited,
            "not_exited": not_exited, "unknown": unknown, "priced": priced, "repriced": repriced, "mean_pct": mean,
            "mean_repriced_pct": mean_repriced}


def _names(broker: int, name: str = "RK Alfa", **contact: Any) -> list[dict[str, Any]]:
    return [{"broker_id": broker, "display_name": name, "firm_id": None, "firm_name": None, "firm_domain": None,
             **contact}]


def _run(args: dict[str, Any], rows: list[dict[str, Any]] | None = None, *, contacts: bool = True,
         names: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], ScriptConn]:
    conn = ScriptConn([(is_board, rows or [head()]), (lambda sql: "FROM brokers_public" in sql, names or [])])
    board_args = BoardArgs.model_validate({"category_type": "prodej", **args})
    return bb.board(conn, board_args, contacts=contacts), conn


def test_the_board_takes_browses_filters_but_the_place_composite_and_the_lenses() -> None:
    """The SPA's request is held to the same registry (lib/brokerBoard.test.ts): one source for both languages."""
    curation = {f.id for f in fr.all_filters() if f.category == fr.CATEGORY_CURATION}
    assert curation == bb.LENSES == {"tags", "collections", "pipeline", "with_estimates", "show_dismissed"}
    assert set(BoardArgs.model_fields) == set(agenda_ids(fr.Agenda.BROWSE)) - {"location"} - curation | OPTIONS
    assert BoardArgs.model_fields["category_type"].is_required()


def test_every_board_filter_is_classified_for_speed() -> None:
    """A Browse filter the board takes with no stated bearing on speed could select on the outcome unnoticed."""
    assert not bb.OUTCOME & bb.NOT_OUTCOME
    assert bb.OUTCOME | bb.NOT_OUTCOME == set(bb.FILTERS)


@pytest.mark.parametrize("fid", sorted(bb.FILTERS))
def test_an_outcome_filter_refuses_speed_and_no_other_does(fid: str) -> None:
    """Each filter set to a value of its own schema's (the capability census's builder)."""
    current = "prodej" if fid == "category_type" else BoardArgs.model_fields[fid].default
    out, _ = _run({fid: _distinct(portable(BoardArgs)["properties"][fid], current)})
    outcome = fid in bb.OUTCOME
    assert (out["metadata"]["speed_refused"], out["metadata"]["speed_refused_by"]) == (
        (bb.OUTCOME_SELECTED, [fid]) if outcome else (None, []))


@pytest.mark.parametrize("args, totals, refused, by", [
    ({"tom_days_max": 30, "status": "active", "portals_excluded": ["idnes"], "portals_excluded_active_only": True},
     {}, bb.OUTCOME_SELECTED, ["status", "tom_days_max", "portals_excluded_active_only"]),
    ({"status": "active"}, {"mixed_type": True}, bb.OUTCOME_SELECTED, ["status"]),
    ({}, {"mixed_main": True}, bb.MIXED_CATEGORY, ["category_main_in"]),
    ({}, {"mixed_main": True, "mixed_type": True}, bb.MIXED_CATEGORY, ["category_type", "category_main_in"]),
    ({}, {"mixed_main": False, "mixed_type": False}, None, []),
], ids=["every outcome filter set, in the agenda's order", "an outcome filter over a mixed cohort", "two property types",
        "two of each", "an empty cohort"])
def test_a_refusal_names_the_filters_to_change_and_volume_still_answers(
        args: dict[str, Any], totals: dict[str, Any], refused: str | None, by: list[str]) -> None:
    out, _ = _run(args, [_row(1, 9, 5, 1, **totals)])
    assert (out["metadata"]["speed_refused"], out["metadata"]["speed_refused_by"]) == (refused, by)
    assert (out["data"][0]["share"] is None) is (refused is not None)
    assert out["data"][0]["properties"] == 9


def test_speed_answers_from_min_n_followed_properties_and_ranks_by_the_wilson_lower_bound() -> None:
    totals = {"cohort_properties": 40, "attributed_properties": 30, "market_exited": 7, "market_not_exited": 5,
              "market_unknown": 2}
    out, _ = _run({}, [_row(1, 12, 4, 1, 2, **totals), _row(2, 9, 2, 2, **totals)])
    one, two = sorted(out["data"], key=lambda r: r["broker_id"])
    assert (one["n"], one["exited"], one["unknown"], one["share"], one["rank"]) == (5, 4, 2, 0.8, wilson_lower(4, 5))
    assert (two["n"], two["share"], two["rank"]) == (4, None, None)
    meta = out["metadata"]
    assert (meta["market"], meta["unknown"], meta["unattributed_share"]) == ({"n": 12, "exited": 7, "share": 7 / 12},
                                                                              2, 0.25)
    assert (meta["min_n"], meta["clean_exits_since"], meta["margin_days"], meta["horizon_days"]) == (
        MIN_N, EXIT_CLEAN_SINCE, EXIT_MARGIN_DAYS, 30)

    empty, conn = _run({})
    assert empty["data"] == [] and conn.executed[-1][1] == {"ids": []}
    assert empty["metadata"]["unattributed_share"] is None and empty["metadata"]["market"]["share"] is None


@pytest.mark.parametrize("sort, order", [("properties", [1, 3, 2, 5, 4]), ("speed", [2, 4, 1, 3, 5])])
def test_the_order_and_its_limit(sort: str, order: list[int]) -> None:
    """properties: most first, ties on broker_id; speed: the ranked first (highest rank first), then the rest by
    properties. Only the rows kept are hydrated."""
    rows = [_row(1, 20, 1, 3), _row(2, 10, 5, 0), _row(3, 15, 0, 0), _row(4, 5, 4, 1), _row(5, 10, 0, 0)]
    out, _ = _run({"sort": sort}, rows)
    assert [r["broker_id"] for r in out["data"]] == order
    limited, conn = _run({"sort": sort, "limit": 2}, rows)
    assert [r["broker_id"] for r in limited["data"]] == order[:2] and conn.executed[-1][1] == {"ids": order[:2]}


@pytest.mark.parametrize("sort, order", [("repriced", [2, 1, 3, 4]), ("mean_change", [3, 1, 2, 4]),
                                         ("mean_repriced_change", [1, 2, 4, 3])])
def test_the_price_figures_show_every_sample_and_rank_the_small_ones_last(sort: str, order: list[int]) -> None:
    """Operator rulings 2026-11-30: the share repriced (by its Wilson lower bound) and the plain averages over the priced
    and over the repriced, the lowest first; every figure is served with its count however small, and one over fewer
    than MIN_N properties ranks after the rest, by properties."""
    rows = [_row(1, 20, 0, 0, prices=(10, 6, -4.0, -9.0)), _row(2, 12, 0, 0, prices=(10, 8, -2.0, -2.5)),
            _row(3, 9, 0, 0, prices=(6, 4, -5.0, -7.0)), _row(4, 30, 0, 0, prices=(4, 4, -20.0, -20.0))]
    out, _ = _run({"sort": sort}, rows)
    assert [r["broker_id"] for r in out["data"]] == order
    one = next(r for r in out["data"] if r["broker_id"] == 1)
    assert (one["repriced_pct"], one["mean_pct"], one["mean_repriced_pct"], one["repriced_rank"]) == (
        60.0, -4.0, -9.0, wilson_lower(6, 10))
    three = next(r for r in out["data"] if r["broker_id"] == 3)
    assert (three["repriced"], three["repriced_pct"], three["mean_repriced_pct"]) == (4, pytest.approx(400 / 6), -7.0)
    four = next(r for r in out["data"] if r["broker_id"] == 4)
    assert (four["priced"], four["repriced_pct"], four["mean_pct"], four["repriced_rank"]) == (
        4, 100.0, -20.0, wilson_lower(4, 4))
    assert out["metadata"]["price_refused_by"] == []


@pytest.mark.parametrize("fid", sorted(bb.PRICE_OUTCOME))
def test_a_filter_on_the_price_change_refuses_the_price_figures(fid: str) -> None:
    """Over a cohort chosen by its price changes the share repriced and the averages answer nothing (volume and the
    counts stand) and the price orders fall back to properties."""
    assert fid in bb.FILTERS
    value = {"price_change_count_min": 1, "price_change_window_days": 30, "total_price_change_pct": -5,
             "recently_changed_days": 7}[fid]
    rows = [_row(1, 5, 0, 0, prices=(10, 9, -9.0, -10.0)), _row(2, 20, 0, 0, prices=(10, 1, -1.0, -10.0))]
    out, _ = _run({fid: value, "sort": "repriced"}, rows)
    assert out["metadata"]["price_refused_by"] == [fid]
    assert [r["broker_id"] for r in out["data"]] == [2, 1]
    assert {(r["priced"], r["repriced_pct"], r["mean_pct"], r["mean_repriced_pct"]) for r in out["data"]} == {
        (10, None, None, None)}


@pytest.mark.parametrize("contacts", [True, False])
def test_the_rows_carry_the_ledgers_broker_fields(contacts: bool) -> None:
    contact = {"primary_email": "a@alfa.cz", "primary_phone": "420700000000"} if contacts else {}
    out, conn = _run({}, [_row(1, 3, 0, 0), _row(2, 2, 0, 0)], contacts=contacts, names=_names(1, **contact))
    assert ("primary_email" in conn.executed[-1][0]) is contacts
    assert list(out["data"][0]) == ["broker_id", "display_name", "firm_id", "firm_name", "firm_domain", *contact,
                                    "properties", "n", "exited", "unknown", "share", "rank", "priced", "repriced",
                                    "repriced_pct", "mean_pct", "mean_repriced_pct", "min_n", "repriced_rank"]
    assert out["data"][0]["display_name"] == "RK Alfa" and out["data"][1]["display_name"] is None


@pytest.mark.parametrize("name", ["RK Alfa", "leak@rk.cz", "Kancelář Honzík <info@honzik.cz>", "+420 777 123 456"])
def test_rank_brokers_is_the_board_without_contacts_firms_or_a_broker_scope(name: str) -> None:
    """Masked as a non-admin's tab: two live brokers' display_name IS their e-mail (toolkit.brokers._redact_shaped)."""
    entry = registry.ENTRIES["rank_brokers"]
    assert set(entry.args.model_fields) == set(BoardArgs.model_fields) - {"firm_ids", "broker_id"}
    assert entry.input_schema["properties"]["limit"]["maximum"] == 50
    conn = ScriptConn([(is_board, [_row(1, 6, 5, 1)]), (lambda sql: "FROM brokers_public" in sql, _names(1, name))])
    out = registry.call(Caller(market=conn), "rank_brokers", {"category_type": "prodej", "sort": "speed"})
    assert "primary_email" not in conn.executed[-1][0]
    (row,) = out["data"]
    assert (row["properties"], row["n"], row["share"], row["rank"]) == (6, 6, 5 / 6, wilson_lower(5, 6))
    assert (row["display_name"] == name) is (name == "RK Alfa")
    assert "@" not in row["display_name"] and "777" not in row["display_name"]
    assert (out["metadata"]["tool"], out["metadata"]["pii_masked"]) == ("broker_board", True)
