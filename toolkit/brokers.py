"""Read-only broker intelligence queries (detail, contacts, inventory, Browse's broker scope).

The server side of the browser read layer (frontend/src/lib/brokers.ts): the
/brokers/* routes (api/routes/brokers.py), the property download and an agent's
get_property_brokers all hit the SAME public views — one definition of "who has
what". A broker's full contact set is NOT exposed by the anon public views (PII),
so broker_contacts here is the only path to it — `apply_pii_policy` is what the
route layer runs over every other envelope so a non-admin caller gets has_email /
has_phone flags instead of the values.

Read-only — no toolkit write exception (rule #5) is added.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from psycopg.rows import dict_row

from toolkit import _now_iso
from toolkit.stats_registry import MIN_N

MAX_BATCH = 1000
_REDACTED = "[redacted]"
_EMAIL_RE = re.compile(r"[^@\s<>,;()\[\]\"']+@[^@\s<>,;()\[\]\"']+\.[a-z]{2,}",
                       re.IGNORECASE)
_PHONE_RE = re.compile(r"^\+?\d[\d\s./()-]{7,17}$")


def _envelope(tool: str, data: Any, filters_used: dict[str, Any], result_count: int,
              data_freshness: str | None) -> dict[str, Any]:
    return {
        "data": data,
        "metadata": {
            "tool": tool,
            "filters_used": filters_used,
            "result_count": result_count,
            "queried_at": _now_iso(),
            "data_freshness": data_freshness,
        },
    }


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None and hasattr(v, "isoformat") else v


def _bounded(ids: list[int]) -> list[int]:
    """Deduped, sorted, capped. The one batch route (POST /brokers/by-listings)
    rejects an over-cap batch outright and get_property_brokers reads in MAX_BATCH
    batches; this slice is only the backstop for a direct toolkit/agent caller,
    which must never silently spill into a huge IN."""
    return sorted({int(i) for i in ids})[:MAX_BATCH]


def apply_pii_policy(envelope: dict[str, Any], *, include_pii: bool) -> dict[str, Any]:
    """Keep or mask broker contact PII, always stamping metadata.pii_masked.

    D1/D2 (2026-08-12 broker E2E review): these reads moved off the static shared
    secret — which shipped inside the SPA bundle until 2026-10-13 — onto real user
    identity, so an ordinary logged-in caller must not receive 2000 brokers' email + phone.
    """
    masked = envelope if include_pii else {**envelope, "data": _mask(envelope.get("data"))}
    return {**masked,
            "metadata": {**(masked.get("metadata") or {}), "pii_masked": not include_pii}}


def _pii_kind(key: str) -> str | None:
    lowered = key.lower()
    return next((k for k in ("email", "phone") if k in lowered), None)


def _redact_shaped(text: str) -> str:
    """Shape rule under the name rule: contact PII also arrives under non-contact
    columns — two live brokers' display_name IS their email address, and the portal
    name field is free text — so a name-only mask promises more than it delivers.
    A phone is matched whole-string only, or a source_url's numeric id would go."""
    if _PHONE_RE.match(text) and sum(c.isdigit() for c in text) >= 9:
        return _REDACTED
    return _EMAIL_RE.sub(_REDACTED, text)


def _like_escape(term: str) -> str:
    """`%` and `_` inside a BOUND LIKE value are still wildcards — psycopg passes
    the value as data and LIKE, correctly, interprets what is in it. Unescaped,
    `@_` was a one-character probe that walked straight under search()'s two-char
    minimum, and a bare `%` seq-scanned brokers_public on every request. Backslash
    is LIKE's own default escape character, so no ESCAPE clause is needed (and none
    is written: a literal backslash in the SQL TEXT would depend on
    standard_conforming_strings, while the bound value never does)."""
    for ch in ("\\", "%", "_"):
        term = term.replace(ch, "\\" + ch)
    return term


def _matches_masked(display_name: Any, term: str) -> bool:
    """Does `term` still match once the row is masked the way it will be returned?

    A non-admin's PREDICATE must not see what their PROJECTION hides, or search is
    an oracle: probe, and the presence of a row (with its broker_id) confirms the
    guess, recovering an email `_redact_shaped` redacted one character at a time.
    Filtering on the masked text — the same function that builds the response —
    keeps every ordinary name findable (only the redacted SPAN stops matching, so
    "Kancelář Honzík <info@honzik.cz>" is still found by "Honzík") and generalises
    to whatever the shape rule learns to redact next."""
    if not isinstance(display_name, str):
        return False
    return term.casefold() in _redact_shaped(display_name).casefold()


def _mask(value: Any) -> Any:
    """Swap every contact column for a has_* flag, recursing into the dossier.

    Matched on the column NAME, not a fixed list of today's columns: these queries
    are `select *` over views a migration can widen (listing_broker_public gained
    its contact pair in 419), so a denylist would leak a new *_email the day it lands.
    The dossier's contact list carries its PII in a generic `value` column no name
    rule can catch, so it is dropped whole — /brokers/{id}/contacts is admin-only.
    `has_email` / `has_phone` mean "a current primary contact is on file", i.e. the
    brokers rollup's primary_email / primary_phone, not every address ever seen —
    and primary_email is picked from the most-recently-seen IDENTITY while
    primary_phone is a max over all of a broker's identities, so a group spanning an
    email-less source can report has_email=false while the dossier still holds the
    address. Firm identifiers (firm_name, firm_domain) are deliberately NOT masked:
    a company's web domain is a business identifier printed on every listing page,
    so `pii_masked` promises that CONTACT VALUES are masked, not that nothing about
    the row is attributable.
    """
    if isinstance(value, list):
        return [_mask(v) for v in value]
    if isinstance(value, str):
        return _redact_shaped(value)
    if not isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    flags: dict[str, bool] = {}
    for key, val in value.items():
        if key == "contacts":
            continue
        kind = _pii_kind(key)
        if kind is None:
            out[key] = _mask(val)
        else:
            flags[kind] = flags.get(kind, False) or bool(val)
    for kind, present in flags.items():
        out[f"has_{kind}"] = present
    return out


def firm_options(conn: Any, *, q: str | None = None, limit: int = 20) -> dict[str, Any]:
    """Companies matching `q` (name or domain), busiest first; an empty query
    browses the top firms instead of returning nothing. `broker_count` is the
    active brokers whose primary firm it is: the brokers the board's firm filter
    selects (api/broker_board.py)."""
    term = (q or "").strip()
    limit = max(1, min(int(limit), 100))
    like = f"%{_like_escape(term)}%"
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT f.id AS firm_id, f.canonical_domain, f.display_name, f.is_franchise, "
            "  count(b.id) AS broker_count "
            "FROM firms f LEFT JOIN brokers b ON b.primary_firm_id = f.id AND b.status = 'active' "
            # display_name is NULL for every franchise domain and any domain
            # under the resolver's 60% modal-label share (migration 190's
            # _FIRM_DISPLAY_NAMES) — canonical_domain must match too, or
            # "mmreality" would find nothing.
            "WHERE (%s = '' OR coalesce(f.display_name, '') ILIKE %s OR f.canonical_domain ILIKE %s) "
            "GROUP BY f.id ORDER BY broker_count DESC, f.canonical_domain LIMIT %s",
            (term, like, like, limit))
        rows = cur.fetchall()
    return _envelope("broker_firm_options", rows, {"query": term, "limit": limit}, len(rows), None)


def search(conn: Any, query: str, *, limit: int = 12,
           include_pii: bool = False) -> dict[str, Any]:
    """Brokers whose display name matches `query` (>=2 chars), busiest first: by
    their live properties, the number every broker surface shows (BROKER_COUNTS_SQL).

    `include_pii` is the caller's identity, not a formatting flag: without it the
    ILIKE ran over the RAW display_name while the response redacted it, so a
    non-admin could binary-search the redacted content back out. Defaults closed,
    so an agent or a new route gets the masked predicate unless it says otherwise.
    """
    term = (query or "").strip()
    limit = max(1, min(int(limit), 100))
    if len(term) < 2:
        return _envelope("broker_search", [], {"query": term, "limit": limit}, 0, None)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {_BROKER_SQL} WHERE p.display_name ILIKE %(like)s "
            "ORDER BY n.active_properties DESC, p.broker_id LIMIT %(limit)s",
            {"like": f"%{_like_escape(term)}%", "limit": limit})
        rows = cur.fetchall()
    if not include_pii:
        rows = [r for r in rows if _matches_masked(r.get("display_name"), term)]
    fresh = max((r["last_seen_at"] for r in rows if r.get("last_seen_at")), default=None)
    for r in rows:
        r["first_seen_at"], r["last_seen_at"] = _iso(r.get("first_seen_at")), _iso(r.get("last_seen_at"))
    return _envelope("broker_search", rows, {"query": term, "limit": limit}, len(rows), _iso(fresh))


def get_broker(conn: Any, broker_id: int) -> dict[str, Any] | None:
    """Full broker dossier: identity row and its numbers + firm memberships +
    regional and category footprint + every distinct contact. Returns None if the
    broker id is unknown / merged away."""
    params = {"broker_id": broker_id}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"SELECT {_BROKER_SQL} WHERE p.broker_id = %(broker_id)s", params)
        broker = cur.fetchone()
        if broker is None:
            return None
        cur.execute(
            "SELECT broker_id, firm_id, firm_domain, firm_name, first_seen_at, last_seen_at, is_current "
            "FROM broker_firm_memberships_public WHERE broker_id = %(broker_id)s "
            "ORDER BY last_seen_at DESC NULLS LAST", params)
        memberships = cur.fetchall()
        region_shares, categories = footprint(cur, broker_id)
        contacts = _contacts(cur, broker_id)
        prices = price_change(cur, broker_id)
    for coll in (broker, *memberships):
        for k in ("first_seen_at", "last_seen_at"):
            if k in coll:
                coll[k] = _iso(coll[k])
    data = {"broker": broker, "memberships": memberships, "region_shares": region_shares,
            "categories": categories, "contacts": contacts, "price_change": prices}
    return _envelope("broker_detail", data, {"broker_id": broker_id}, 1, broker.get("last_seen_at"))


# The broker's inventory, one row per property of the book that Browse serves (the footprint's join): the property's
# label, type and area, and the broker's own spell there: whether an ad of theirs still runs, their portals, their
# last price and the change from their first (the pair the price figures count, which also count the book's rows
# Browse does not serve yet; no change without a price step). Live spells first, newest first; `last_seen_at` = when the spell ended, the
# property's last sighting while it runs. `{place}` is Browse's place predicate (api.location_filter.district_where);
# `total` counts every row the selection holds (on the first page, before the keyset narrows it).
_BROKER_PROPERTIES_SQL = """
    SELECT b.property_id, l.listing_id, l.display_label, l.category_main, l.category_type, l.disposition, l.subtype,
           l.area_m2, b.is_active, b.all_sources, b.active_sources, b.last_price_czk AS price_czk,
           (CASE WHEN b.price_changes > 0
                 THEN measure_price_change_pct(b.first_price_czk, b.last_price_czk) END)::float8 AS price_change_pct,
           b.price_changes AS price_change_count, coalesce(b.ended_at, l.last_seen_at) AS last_seen_at,
           coalesce(b.ended_at, b.started_at) AS sort_at, count(*) OVER () AS total
    FROM broker_book b JOIN browse_list l USING (property_id)
    WHERE b.broker_id = %(broker_id)s
      AND (%(category_main)s::text IS NULL OR l.category_main = %(category_main)s)
      AND (%(category_type)s::text IS NULL OR l.category_type = %(category_type)s)
      AND {place}
      AND (%(after_id)s::bigint IS NULL OR (b.is_active, coalesce(b.ended_at, b.started_at), b.property_id)
                                           < (%(after_active)s::boolean, %(after_at)s::timestamptz, %(after_id)s))
    ORDER BY b.is_active DESC, sort_at DESC, b.property_id DESC
    LIMIT %(limit)s
"""
BROKER_PROPERTIES_PAGE = 100


def broker_properties(conn: Any, broker_id: int, *, category_main: str | None = None,
                      category_type: str | None = None, districts: Sequence[Any] = (),
                      after: tuple[bool, str, int] | None = None,
                      limit: int = BROKER_PROPERTIES_PAGE) -> dict[str, Any]:
    """A page of the broker's book, one row per property, optionally one type, one deal and Browse's place chips
    (`api.location_filter.DistrictChip`). `after` is the last row's `metadata.next_after` (its spell status, sort time
    and property id); a full page names the next one. The first page's `metadata.total` counts the whole selection."""
    from api.location_filter import district_where

    limit = max(1, min(int(limit), 500))
    after_active, after_at, after_id = after or (None, None, None)
    place, place_params = district_where(districts, "l")
    filters = {"broker_id": broker_id, "category_main": category_main, "category_type": category_type}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_BROKER_PROPERTIES_SQL.format(place=" AND ".join(place) or "true"),
                    {**filters, **place_params, "after_active": after_active, "after_at": after_at,
                     "after_id": after_id, "limit": limit})
        rows = cur.fetchall()
    total = (rows[0]["total"] if rows else 0) if after is None else None
    last = rows[-1] if len(rows) == limit else None
    next_after = [last["is_active"], _iso(last["sort_at"]), last["property_id"]] if last else None
    fresh = max((r["last_seen_at"] for r in rows if r.get("last_seen_at")), default=None)
    for r in rows:
        del r["sort_at"], r["total"]
        r["last_seen_at"] = _iso(r.get("last_seen_at"))
    used = {**filters, "districts": [{"level": c.level, "id": c.id, "excluded": c.excluded} for c in districts]}
    envelope = _envelope("broker_properties", rows, {**used, "limit": limit}, len(rows), _iso(fresh))
    envelope["metadata"].update(next_after=next_after, total=total)
    return envelope


def book_rule_sql(alias: str) -> str:
    """MS19's broker side, THE one rendering: the portal rule (migration 657) over a `broker_book` row (692), so
    "broker + portal" means ONE ad of the broker on `%(portals)s` (any, with none) in `%(status)s`, the names the
    property side binds. The property's own status and every exclusion are the caller's."""
    return (f"portal_status_matches({alias}.is_active, {alias}.all_sources, {alias}.active_sources, "
            "%(portals)s::text[], %(status)s::text)")


# A broker's own numbers are its book (operator ruling 4, docs/design/broker-board.md): the properties with an ad of
# the broker, live while one of those ads runs (a live ad makes its property live). The board reads the same book
# inside a Browse cohort.
_COUNTS = "count(*) AS properties, count(*) FILTER (WHERE b.is_active) AS active_properties"
# The counts as a LATERAL to a `p.broker_id`.
BROKER_COUNTS_SQL = f"LATERAL (SELECT {_COUNTS} FROM broker_book b WHERE b.broker_id = p.broker_id) n"
# A broker row and its numbers (brokers_public carries no count since migration 693: they are the book's).
_BROKER_SQL = ("p.broker_id, p.display_name, p.primary_email, p.primary_phone, p.firm_id, p.firm_domain, p.firm_name, "
               "p.firm_is_franchise, p.source_count, p.distinct_source_count, p.first_seen_at, p.last_seen_at, n.* "
               f"FROM brokers_public p CROSS JOIN {BROKER_COUNTS_SQL}")
# The numbers by region and by category, over the book's properties Browse serves (a property without a region,
# foreign, or not yet published counts only in the totals). A region is named by the RÚIAN register.
_FOOTPRINT_SQL = f"""
    SELECT grouping(l.region_id) = 0 AS by_region, l.region_id AS geo_id, k.name, l.category_main, l.category_type,
           {_COUNTS}
    FROM broker_book b JOIN browse_list l USING (property_id)
    LEFT JOIN ruian_place_names_public k ON k.level = 'kraj' AND k.code = l.region_id
    WHERE b.broker_id = %(broker_id)s
    GROUP BY GROUPING SETS ((l.region_id, k.name), (l.category_main, l.category_type))
    ORDER BY active_properties DESC, properties DESC, k.name, l.category_main, l.category_type
"""


# How much a broker changes prices, over a set of their book rows (migration 770): per property, the change from the
# broker's own first price to their last on their most-repriced ad there. THE one definition the dossier and the board
# read (operator ruling 2026-11-30: the share repriced and two plain averages, no median). `priced` = the rows with
# both prices, `repriced` = the priced ones with a price step (a price cut and restored included, ruling 2026-11-24),
# `mean_pct` = the average change over the priced (an unchanged one counts 0), `mean_repriced_pct` = over the repriced.
def price_figures_sql(alias: str) -> str:
    """The figures' aggregates over a relation `alias` carrying a book row's first_price_czk / last_price_czk /
    price_changes."""
    pct = f"measure_price_change_pct({alias}.first_price_czk, {alias}.last_price_czk)"
    repriced = f"{alias}.price_changes > 0"
    return (f"count({pct}) AS priced, count({pct}) FILTER (WHERE {repriced}) AS repriced, "
            f"avg({pct})::float8 AS mean_pct, (avg({pct}) FILTER (WHERE {repriced}))::float8 AS mean_repriced_pct")


def price_figures(r: Mapping[str, Any]) -> dict[str, Any]:
    """One set of figures as served, each from one property up beside its count (operator ruling 2026-11-30: a small
    sample is shown with its n, never hidden); under `min_n` a reader marks it small and an order ranks it last."""
    priced, repriced = r["priced"], r["repriced"]
    return {"priced": priced, "repriced": repriced,
            "repriced_pct": 100 * repriced / priced if priced else None,
            "mean_pct": r["mean_pct"], "mean_repriced_pct": r["mean_repriced_pct"], "min_n": MIN_N}


_PRICE_CHANGE_SQL = f"""
    SELECT grouping(b.is_active) = 1 AS every, b.is_active, {price_figures_sql("b")}
    FROM broker_book b
    WHERE b.broker_id = %(broker_id)s
    GROUP BY GROUPING SETS ((), (b.is_active))
"""


def price_change(cur: Any, broker_id: int) -> dict[str, dict[str, Any]]:
    """The broker's price figures over every property of the book (`all`), those with an ad of theirs still running
    (`active`) and the rest (`inactive`) (a dict_row cursor)."""
    empty = {"priced": 0, "repriced": 0, "mean_pct": None, "mean_repriced_pct": None}
    out = {k: price_figures(empty) for k in ("all", "active", "inactive")}
    cur.execute(_PRICE_CHANGE_SQL, {"broker_id": broker_id})
    for r in cur.fetchall():
        out["all" if r["every"] else "active" if r["is_active"] else "inactive"] = price_figures(r)
    return out


def footprint(cur: Any, broker_id: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The broker's numbers per region and per category and deal type, busiest first (a dict_row cursor)."""
    cur.execute(_FOOTPRINT_SQL, {"broker_id": broker_id})
    rows = cur.fetchall()
    regions = [{k: r[k] for k in ("geo_id", "name", "properties", "active_properties")}
               for r in rows if r["by_region"] and r["geo_id"] is not None]
    categories = [{k: r[k] for k in ("category_main", "category_type", "properties", "active_properties")}
                  for r in rows if not r["by_region"]]
    return regions, categories


# No listing_location join: browse_list serves a property only when its canonical ad is placed (rule 25), and that is
# the read this allowlist narrows.
_BROKER_PROPERTY_IDS_SQL = f"""
    SELECT b.property_id FROM broker_book b
    WHERE b.broker_id = %(broker_id)s AND {book_rule_sql("b")}
    ORDER BY b.property_id LIMIT %(limit)s
"""


def broker_property_ids(conn: Any, broker_id: int, *, status: str = "any",
                        portals: Sequence[str] = (), limit: int = 50_000) -> dict[str, Any]:
    """The properties where the broker has an ad on `portals` in `status` (the portal rule's portal
    side, MS19): Browse's `brokerId` allowlist (frontend/src/lib/queries.ts `resolveBrokerPrefilter`), complete up to `limit`,
    because a silently truncated allowlist under-plots the map; `limit + 1` detects an overflow."""
    limit = max(1, min(int(limit), 50_000))
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_BROKER_PROPERTY_IDS_SQL, {
            "broker_id": broker_id, "portals": list(portals), "status": status,
            "limit": limit + 1})
        ids = [r["property_id"] for r in cur.fetchall()]
    capped = len(ids) > limit
    if capped:
        ids = ids[:limit]
    envelope = _envelope("broker_property_ids", ids,
                         {"broker_id": broker_id, "status": status, "portals": list(portals)},
                         len(ids), None)
    envelope["metadata"]["capped"] = capped
    return envelope


def listing_brokers(conn: Any, listing_ids: list[int]) -> dict[str, Any]:
    """The brokers behind many listings in one round-trip, keyed on the surrogate
    listing_id: the property page's broker list and the pipeline board's broker line."""
    ids = _bounded(listing_ids)
    rows: list[dict[str, Any]] = []
    if ids:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT * FROM listing_broker_public WHERE listing_id = ANY(%s)", (ids,))
            rows = cur.fetchall()
    return _envelope("listing_brokers", rows, {"listing_ids": ids}, len(rows), None)


def property_brokers(
    ads: list[dict[str, Any]], by_listing: dict[int, dict[str, Any]], canonical_id: int
) -> tuple[list[dict[str, Any]], bool]:
    """lib/brokers.propertyBrokers (MS7): the brokers of the active ads, one per person carrying
    the ads that person advertises (`ads`), the canonical ad's first; with no active ad,
    those of all its ads, flagged."""
    active = [a for a in ads if a["is_active"]]
    pool = active or ads
    ordered = sorted(pool, key=lambda a: a["id"] != canonical_id)
    seen: dict[int, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for ad in ordered:
        b = by_listing.get(ad["id"])
        if b is None:
            continue
        row = seen.get(b["broker_id"])
        if row is None:
            row = seen[b["broker_id"]] = {**b, "ads": []}
            out.append(row)
        row["ads"].append(ad)
    return out, not active


def broker_contacts(conn: Any, broker_id: int) -> dict[str, Any]:
    """Every distinct (kind, value) contact across a broker's identities — the full
    reachable set for outreach. PII; this is not exposed by the anon public views."""
    with conn.cursor(row_factory=dict_row) as cur:
        contacts = _contacts(cur, broker_id)
    return _envelope("broker_contacts", contacts, {"broker_id": broker_id}, len(contacts), None)


def _contacts(cur: Any, broker_id: int) -> list[dict[str, Any]]:
    cur.execute(
        "SELECT c.kind, c.value, array_agg(DISTINCT c.source ORDER BY c.source) AS sources, "
        "  max(c.last_seen_at) AS last_seen_at "
        "FROM broker_identity_contacts c "
        "JOIN broker_identities bi ON bi.id = c.broker_identity_id "
        "WHERE bi.broker_id = %s "
        "GROUP BY c.kind, c.value ORDER BY c.kind, max(c.last_seen_at) DESC", (broker_id,))
    rows = cur.fetchall()
    for r in rows:
        r["last_seen_at"] = _iso(r.get("last_seen_at"))
    return rows
