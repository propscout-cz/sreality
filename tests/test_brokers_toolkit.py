"""toolkit.brokers query shape + PII policy — through a fake cursor, no DB.

The route tests mock the toolkit away, so the WHERE clause is exactly what they
cannot see: a lookup keyed on sreality_id silently returns nothing for the eight
portals that insert NULL there, which reads as "unattributed", not as a bug.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from tests._cursor_stub import _Conn
from toolkit import brokers


def test_listing_brokers_dedupes_and_skips_the_query_when_empty() -> None:
    conn = _Conn([{"listing_id": 7}])
    out = brokers.listing_brokers(conn, [9, 7, 9])
    assert conn.cur.seen[0][1] == ([7, 9],)
    assert out["metadata"]["filters_used"]["listing_ids"] == [7, 9]

    empty = _Conn()
    assert brokers.listing_brokers(empty, [])["data"] == []
    assert empty.cur.seen == []


def test_batch_reads_are_bounded() -> None:
    conn = _Conn()
    brokers.listing_brokers(conn, list(range(5000)))
    assert len(conn.cur.seen[0][1][0]) == 1000


def test_broker_property_ids_reads_the_brokers_book_under_the_portal_rule() -> None:
    """MS19 (657): one ad satisfies broker AND portal, so the portal side and its status are the portal rule over the
    broker's book row (migration 692: the broker's ads on the property, one identity per portal); the property's own
    status is the caller's. One rendering of that side, the board's too. No listing_location join (the read model
    serves a property by its canonical ad's place)."""
    conn = _Conn([{"property_id": 10}, {"property_id": 11}])
    out = brokers.broker_property_ids(conn, 4, status="active", portals=("idnes",), limit=100)
    sql, params = conn.cur.seen[0]
    flat = " ".join(sql.split())
    assert flat == ("SELECT b.property_id FROM broker_book b WHERE b.broker_id = %(broker_id)s AND "
                    f"{brokers.book_rule_sql('b')} ORDER BY b.property_id LIMIT %(limit)s")
    assert brokers.book_rule_sql("b") == (
        "portal_status_matches(b.is_active, b.all_sources, b.active_sources, %(portals)s::text[], %(status)s::text)")
    assert params == {"broker_id": 4, "portals": ["idnes"], "status": "active", "limit": 101}
    assert out["data"] == [10, 11]
    assert out["metadata"]["capped"] is False
    assert out["metadata"]["result_count"] == 2
    assert out["metadata"]["filters_used"] == {"broker_id": 4, "status": "active",
                                               "portals": ["idnes"]}


def test_broker_property_ids_defaults_to_every_ad_of_the_broker() -> None:
    conn = _Conn([])
    brokers.broker_property_ids(conn, 4)
    _, params = conn.cur.seen[0]
    assert params == {"broker_id": 4, "portals": [], "status": "any", "limit": 50_001}


def test_broker_property_ids_reports_and_trims_an_overflow() -> None:
    """The limit+1 fetch is how `capped` is detected without a second COUNT query.

    RED by: fetching exactly `limit` rows and always reporting capped=False — a
    truly-oversized broker would then silently under-plot the map with no signal.
    """
    conn = _Conn([{"property_id": 1}, {"property_id": 2}, {"property_id": 3}])
    out = brokers.broker_property_ids(conn, 4, limit=2)
    assert out["data"] == [1, 2]
    assert out["metadata"]["capped"] is True


def test_broker_property_ids_clamps_limit() -> None:
    conn = _Conn([])
    brokers.broker_property_ids(conn, 4, limit=999_999)
    _, params = conn.cur.seen[0]
    assert params["limit"] == 50_001


def _property_row(pid: int, active: bool, at: datetime, total: int = 1) -> dict:
    return {"property_id": pid, "is_active": active, "sort_at": at, "last_seen_at": at, "total": total}


def test_broker_properties_reads_one_row_per_property_of_the_book() -> None:
    """The inventory is the book joined to Browse's row: the broker's own status, portals, last price and the change
    from the pair the price figures count (none without a price step), never an ad-grain view."""
    at = datetime(2026, 11, 24, tzinfo=UTC)
    conn = _Conn([_property_row(10, True, at)])
    out = brokers.broker_properties(conn, 4, category_main="byt", category_type="prodej")
    sql, params = conn.cur.seen[0]
    flat = " ".join(sql.split())
    assert "FROM broker_book b JOIN browse_list l USING (property_id)" in flat
    assert "b.last_price_czk AS price_czk" in flat
    assert ("CASE WHEN b.price_changes > 0 THEN measure_price_change_pct(b.first_price_czk, b.last_price_czk) END"
            in flat)
    assert "broker_listings_public" not in flat and "listing_price_history" not in flat
    assert flat.endswith("ORDER BY b.is_active DESC, sort_at DESC, b.property_id DESC LIMIT %(limit)s")
    assert "AND true AND" in flat and "count(*) OVER () AS total" in flat
    assert params == {"broker_id": 4, "category_main": "byt", "category_type": "prodej", "after_active": None,
                      "after_at": None, "after_id": None, "limit": brokers.BROKER_PROPERTIES_PAGE}
    assert out["data"] == [{"property_id": 10, "is_active": True, "last_seen_at": at.isoformat()}]
    assert (out["metadata"]["next_after"], out["metadata"]["total"]) == (None, 1)


def test_broker_properties_narrows_by_browses_place_chips() -> None:
    """The place is Browse's one predicate (api.location_filter.district_where) over the browse_list row, and the first
    page counts the whole selection."""
    from api.location_filter import DistrictChip, district_where

    chips = [DistrictChip(name="", level="kraj", id=19), DistrictChip(name="", level="obec", id=554782, excluded=True)]
    at = datetime(2026, 11, 24, tzinfo=UTC)
    conn = _Conn([_property_row(10, True, at, total=37)])
    out = brokers.broker_properties(conn, 4, districts=chips)
    sql, params = conn.cur.seen[0]
    place, place_params = district_where(chips, "l")
    assert all(fragment in sql for fragment in place) and place_params.items() <= params.items()
    assert out["metadata"]["total"] == 37
    assert out["metadata"]["filters_used"]["districts"] == [{"level": "kraj", "id": 19, "excluded": False},
                                                           {"level": "obec", "id": 554782, "excluded": True}]


def test_broker_properties_names_the_next_page_only_after_a_full_one() -> None:
    at = datetime(2026, 11, 24, tzinfo=UTC)
    conn = _Conn([_property_row(11, True, at), _property_row(10, False, at)])
    out = brokers.broker_properties(conn, 4, limit=2, after=(True, "2026-11-25T00:00:00+00:00", 12))
    _, params = conn.cur.seen[0]
    assert (params["after_active"], params["after_at"], params["after_id"]) == (
        True, "2026-11-25T00:00:00+00:00", 12)
    assert out["metadata"]["next_after"] == [False, at.isoformat(), 10]
    assert out["metadata"]["total"] is None, "a later page counts what is left, never the selection"
    assert all("sort_at" not in r and "total" not in r for r in out["data"])


def test_firm_options_with_no_query_browses_the_top_firms_by_broker_count() -> None:
    """broker_count is the active brokers whose PRIMARY firm it is, the brokers the board's firm filter selects, so a
    chip's number is what picking it narrows to. The empty term short-circuits the WHERE via `%s = ''`."""
    conn = _Conn([{"firm_id": 1, "canonical_domain": "re-max.cz"}])
    out = brokers.firm_options(conn)
    sql, params = conn.cur.seen[0]
    assert "FROM firms f LEFT JOIN brokers b ON b.primary_firm_id = f.id AND b.status = 'active'" in sql
    assert "ORDER BY broker_count DESC, f.canonical_domain" in sql
    assert params == ("", "%%", "%%", 20)
    assert out["metadata"]["filters_used"]["query"] == ""


def test_firm_options_searches_display_name_or_domain() -> None:
    """mmreality.cz is a franchise domain, excluded from _FIRM_DISPLAY_NAMES, so
    display_name is NULL and only canonical_domain carries the searchable text —
    the predicate must check both columns or the company's own name finds nothing."""
    conn = _Conn([])
    brokers.firm_options(conn, q="mmreality")
    sql, params = conn.cur.seen[0]
    assert "coalesce(f.display_name, '') ILIKE %s OR f.canonical_domain ILIKE %s" in sql
    assert params == ("mmreality", "%mmreality%", "%mmreality%", 20)


def test_firm_options_escapes_like_metacharacters() -> None:
    conn = _Conn([])
    brokers.firm_options(conn, q="100%")
    _, params = conn.cur.seen[0]
    assert params == ("100%", "%100\\%%", "%100\\%%", 20)


def test_firm_options_clamps_limit() -> None:
    conn = _Conn([])
    brokers.firm_options(conn, limit=500)
    _, params = conn.cur.seen[0]
    assert params[-1] == 100


def test_search_ranks_on_the_brokers_own_numbers() -> None:
    """Ruling 4: a broker's numbers are its book's, the ones the dossier shows, so the order is by live properties.
    Named columns, never `*`: brokers_public still carries counts nothing writes."""
    conn = _Conn([{"broker_id": 1}])
    brokers.search(conn, "novak")
    sql, params = conn.cur.seen[0]
    assert sql.endswith("WHERE p.display_name ILIKE %(like)s ORDER BY n.active_properties DESC, p.broker_id "
                        "LIMIT %(limit)s")
    assert f"FROM brokers_public p CROSS JOIN {brokers.BROKER_COUNTS_SQL}" in sql
    assert "p.*" not in sql and not re.search(r"\b(cz_)?(active_)?(listing|property)_count\b", sql)
    assert params == {"like": "%novak%", "limit": 12}


def test_search_still_short_circuits_a_one_character_query() -> None:
    conn = _Conn()
    assert brokers.search(conn, "a")["data"] == []
    assert conn.cur.seen == []


def test_search_is_not_an_oracle_over_what_the_mask_redacts() -> None:
    """Three live brokers' display_name IS their email address, which _redact_shaped
    hides from a non-admin — but the ILIKE ran over the RAW column, so presence or
    absence of a row confirmed each guess and the address came back one character at
    a time. Every route test stubs `search`, so only a toolkit-level test sees this.
    """
    row = {"broker_id": 19344, "display_name": "petr.novak@pjreality.cz"}

    hidden = brokers.search(_Conn([dict(row)]), "el@pj")
    assert hidden["data"] == [] and hidden["metadata"]["result_count"] == 0
    # ...while an admin, who gets the value anyway, still searches it
    assert brokers.search(_Conn([dict(row)]), "el@pj",
                          include_pii=True)["data"][0]["broker_id"] == 19344


def test_search_still_finds_the_unredacted_part_of_a_name() -> None:
    """The fix must not make a broker unfindable: only the redacted SPAN stops
    matching, so the human-readable half of the name still answers for everyone."""
    row = {"broker_id": 10444,
           "display_name": "Realitní kancelář Honzík <info@honzik.cz>"}
    assert brokers.search(_Conn([dict(row)]), "Honzík")["data"][0]["broker_id"] == 10444
    assert brokers.search(_Conn([dict(row)]), "honzÍk")["data"] != []
    # an ordinary name is untouched by the mask and behaves exactly as before
    plain = {"broker_id": 1, "display_name": "Jan Novák"}
    assert brokers.search(_Conn([dict(plain)]), "nov")["data"][0]["broker_id"] == 1


def test_search_escapes_like_metacharacters_in_the_bound_term() -> None:
    """psycopg binds the value as data, but LIKE still reads `%` and `_` inside it
    as wildcards: `@_` was a ONE-character probe under the two-char minimum, and a
    bare `%` seq-scanned brokers_public on every request."""
    conn = _Conn([])
    brokers.search(conn, "@_")
    # backslash is LIKE's own default escape, so no ESCAPE clause is needed — and
    # writing one would put a literal backslash in the SQL TEXT
    assert conn.cur.seen[0][1]["like"] == "%@\\_%"
    conn = _Conn([])
    brokers.search(conn, "100%")
    assert conn.cur.seen[0][1]["like"] == "%100\\%%"


def test_policy_masks_a_dossier_but_leaves_an_admin_alone() -> None:
    envelope = {
        "data": {"broker": {"broker_id": 1, "display_name": "RK Alfa",
                            "primary_email": "a@b.cz", "primary_phone": None},
                 "memberships": [{"firm_id": 3, "firm_domain": "alfa.cz"}],
                 "contacts": [{"kind": "email", "value": "a@b.cz"}]},
        "metadata": {"tool": "broker_detail"},
    }
    masked = brokers.apply_pii_policy(envelope, include_pii=False)
    assert masked["data"]["broker"] == {"broker_id": 1, "display_name": "RK Alfa",
                                        "has_email": True, "has_phone": False}
    assert "contacts" not in masked["data"]
    assert masked["data"]["memberships"] == [{"firm_id": 3, "firm_domain": "alfa.cz"}]
    assert masked["metadata"] == {"tool": "broker_detail", "pii_masked": True}
    # the source envelope is not mutated — the admin path must still see everything
    assert envelope["data"]["broker"]["primary_email"] == "a@b.cz"

    full = brokers.apply_pii_policy(envelope, include_pii=True)
    assert full["data"] == envelope["data"]
    assert full["metadata"]["pii_masked"] is False


def test_policy_redacts_a_contact_hiding_under_a_non_contact_column() -> None:
    """The name rule can't see PII under a name it doesn't recognise, and two live
    brokers' display_name IS their email address — `pii_masked: true` must not be a
    stronger promise than what the mask delivers."""
    out = brokers.apply_pii_policy(
        {"data": [{"broker_id": 1, "display_name": "jan.novak@rk.cz"},
                  {"broker_id": 2, "display_name": "+420 777 123 456"},
                  {"broker_id": 3, "display_name": "Jan Novák (jan@rk.cz)"}],
         "metadata": {}}, include_pii=False)
    assert [r["display_name"] for r in out["data"]] == [
        "[redacted]", "[redacted]", "Jan Novák ([redacted])"]


def test_policy_leaves_a_url_and_a_timestamp_intact() -> None:
    """A whole-string-only phone rule: source_url carries a 9-digit listing id."""
    url = "https://www.sreality.cz/detail/prodej/byt/praha/123456789"
    out = brokers.apply_pii_policy(
        {"data": [{"source_url": url, "last_seen_at": "2026-08-12T09:00:00+00:00",
                   "locality": "Praha 8 - Libeň", "area_m2": 74.5}],
         "metadata": {}}, include_pii=False)
    assert out["data"][0] == {"source_url": url, "locality": "Praha 8 - Libeň",
                              "last_seen_at": "2026-08-12T09:00:00+00:00",
                              "area_m2": 74.5}


def test_policy_leaves_an_admin_envelope_untouched_by_the_shape_rule() -> None:
    envelope = {"data": [{"display_name": "jan.novak@rk.cz"}], "metadata": {}}
    assert brokers.apply_pii_policy(
        envelope, include_pii=True)["data"][0]["display_name"] == "jan.novak@rk.cz"


def test_policy_masks_a_contact_column_no_denylist_would_know() -> None:
    """The views behind these reads are read `select *` and have been widened by
    migration twice already, so the rule is the column NAME, not a fixed list."""
    out = brokers.apply_pii_policy(
        {"data": [{"broker_id": 1, "secondary_email": "x@y.cz", "mobile_phone": None}],
         "metadata": {}}, include_pii=False)
    assert out["data"] == [{"broker_id": 1, "has_email": True, "has_phone": False}]
