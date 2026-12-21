"""New-listing notifications ("Watchdog") backend (Phase U2.7).

Two responsibilities:

1. CRUD over `notification_subscriptions` — the operator's saved
   filter specs. Each row holds a name + a `WatchdogFilterSpec` JSONB
   blob whose field names are filter-registry ids (`toolkit/filter_registry.py`).

2. The three producer steps (`match_once`, `match_changes_once`, `match_lifecycle_once`),
   run every 300 s by the realtime worker's `notifications` lane, their one caller and
   clock (the API runs none since W2b). They write one `notification_dispatches` row per
   event (a watchdog's 'new' each time a property enters its slice, migration 735), a
   watchdog only for the kinds it tells (`notify_kinds`); the one identity index
   (`EVENT_IDENTITY`, migration 653) makes every re-run idempotent. A watchdog tells a
   property only once it is PUBLISHED — stamped by the maintenance pass, the rule
   Browse serves by (`toolkit/publication.py`, migrations 668/747).

`WatchdogFilterSpec` is intentionally a separate model from
`ComparableFilters`: the watchdog matcher does NOT require a target
lat/lng (district / disposition / price filters alone are useful), but
DOES accept the map box Browse filters on ("alert me about anything in
this area"), and it carries the city-quality filters rule 17 keeps off the
cohort model. `_build_match_clauses` renders it over `properties_public`
through the one filter compiler (`toolkit/filter_compiler.compile_filter_where`)
that also renders every estimation cohort, so the matcher and the cohort
tools cannot disagree on what a filter means. One named exception: a portal
matches when ANY of the property's ads is on it here (MS19, `all_sources`),
and the canonical ad's own portal on the cohorts.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Literal, get_args

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, field_validator, model_validator

from api.cursor import decode_cursor, encode_cursor
from api.location_filter import DistrictChip, MapBounds, MapCircle, area_where, district_where, one_area
from location_data.claims_common import served_location_predicate
from toolkit.filter_compiler import PROPERTIES_GRAIN, compile_filter_where
from toolkit.filter_registry import CATEGORY_VELOCITY, REGISTRY
from toolkit.property_carriers import NOTIFICATION_EVENTS_SHARED_LOCK_SQL
from toolkit.publication import published_property_predicate, visible_since_sql

if TYPE_CHECKING:
    import psycopg

LOG = logging.getLogger(__name__)

# The three producers (rule 16; CHECK notification_dispatches_source_ck, narrowed by migration 656,
# which deleted the system_health history: ruling R2 (b)).
SourceKind = Literal["watchdog", "collection_monitor", "share"]

# The six property events the producers detect, in the order a watchdog or a collection stores the
# ones it tells (migrations 735, 754, `notify_kinds` on each). A watchdog chooses from all six; a
# collection from every kind but 'new': a property it holds is never new to it.
WatchdogKind = Literal["new", "price_drop", "price_rise", "inactive", "reactivated", "new_source"]
WATCHDOG_KINDS: tuple[str, ...] = get_args(WatchdogKind)
KIND_ORDER = WATCHDOG_KINDS
CollectionKind = Literal["price_drop", "price_rise", "inactive", "reactivated", "new_source"]
COLLECTION_KINDS: tuple[str, ...] = get_args(CollectionKind)
PRICE_KINDS = ("price_drop", "price_rise")
LIFECYCLE_KINDS = ("inactive", "reactivated", "new_source")
# Why a New match entered its watchdog's slice (`notification_dispatches.match_reason`, migration 735),
# in the order the pass names one when several hold. NULL on a 'new' written before 735 = 'listed';
# 'back' is on rows written before migration 754 only (a return is its own kind since).
MATCH_REASONS = ("listed", "back", "price", "portal", "changed", "other")


def normalize_notify_kinds(kinds: list[str]) -> list[str]:
    """The kinds as a watchdog or collection stores them: each once, in KIND_ORDER. Refused when empty."""
    out = [k for k in KIND_ORDER if k in kinds]
    if not out:
        raise ValueError("choose at least one event to be notified about")
    return out


NotifyKinds = Annotated[list[WatchdogKind], AfterValidator(normalize_notify_kinds)]
CollectionNotifyKinds = Annotated[list[CollectionKind], AfterValidator(normalize_notify_kinds)]

# ONE event identity (rule 16; ruling 2026-12-21): what happened, to which property, for which account.
# Who caught it (a watchdog, a collection) is a row of notification_dispatch_triggers (migration 785),
# never part of it, so two sources catching one market event share one notification. NULLS NOT
# DISTINCT over the rows that are not a marked repeat (migration 786's unique index). Every producer
# and the share grant conflict on it; the merge carrier (toolkit/property_carriers.Dispatches) marks a
# retired property's alert a duplicate on it.
EVENT_IDENTITY: tuple[str, ...] = (
    "account_id", "change_kind", "property_id", "event_ref", "actor_account_id",
)
# Target-less: wave 1 deploys before 786 builds its index, and 653's eight-column index, NULLS NOT
# DISTINCT over source columns no producer writes any more, absorbs the same repeat until then.
# Migration 787's wave names 786's index here.
ON_EVENT_CONFLICT = "ON CONFLICT DO NOTHING"


# --- filter spec ----------------------------------------------------------


class WatchdogFilterSpec(BaseModel):
    """JSON shape persisted in `notification_subscriptions.filter_spec`.

    Field names are registry ids (`toolkit/filter_registry.py`) for what the
    Browse sidebar exposes; the matcher converts this into a parameterised
    WHERE clause via `_build_match_clauses`. Every field defaults to
    `None` so a watchdog can be as wide ("any apartment for rent") or
    narrow ("furnished 3+kk in Praha 2 under 30 000 Kč near these
    coordinates") as the operator wants.

    The map area is optional: a box (`bounds`, Browse's viewport) or a true
    circle (`circle`, Browse's centre + radius), never both, so a watchdog
    saved from Browse watches the rows Browse showed. Place chips are an
    independent AND; null everywhere = no restriction.
    """

    # Category. `category_type` (deal type) stays single-valued — rent and
    # sale are different price scales, so Browse keeps it an exclusive pill;
    # its default targets "for rent" so a blank-save watchdog isn't every
    # deal type. `category_main_in` is multi-select (a listing matches if
    # its category_main is in the list); null = no constraint. Mirrors the
    # Browse split (scalar category_type, multi category_main_in) and the
    # dispositions / disposition_match precedent.
    category_main_in: list[str] | None = None
    category_type: str | None = "pronajem"
    category_sub_cb: int | None = None

    # Portal-agnostic property sub-type (multi-select; matches any).
    subtype: list[str] | None = None

    # Disposition (multi-select; matches any).
    dispositions: list[str] | None = None

    # The map area (rule 16): a box or a circle, tested by the predicate Browse's list and both stats RPCs test.
    bounds: MapBounds | None = None
    circle: MapCircle | None = None

    # Place. Each chip is a `DistrictChip` — a LEVEL plus a RÚIAN CODE
    # (`api/location_filter.py`), the one predicate Browse, Stats, the map and
    # this matcher share (rule 16). A chip without both is refused (422).
    districts: list["DistrictChip"] | None = None

    # Price + area bounds.
    min_price_czk: int | None = None
    max_price_czk: int | None = None
    # When true AND a price bound is set, keep no-price (price_czk IS NULL)
    # listings instead of dropping them. No-op when no bound is set. Mirrors
    # the Browse toggle so a saved alert means the same thing (rule #16).
    include_no_price: bool = False
    # Price per m²: properties_public.price_per_m2, i.e. measure_price_per_m2
    # (migration 425) -- basis-resolved from (category_main, category_type) and
    # withheld below its basis floor. Rows with no area, no price, an
    # undecidable basis, or a sub-floor price fall out when either bound is set.
    min_price_per_m2: float | None = None
    max_price_per_m2: float | None = None
    # MF gross rental yield %: properties_public's read-time mf_reference() (migrations 565 + 567).
    # Sale flats with a value only -- a town-level range carries no yield.
    min_mf_gross_yield_pct: float | None = None
    max_mf_gross_yield_pct: float | None = None
    min_area_m2: float | None = None
    max_area_m2: float | None = None
    min_usable_area: float | None = None
    max_usable_area: float | None = None
    min_estate_area: float | None = None
    max_estate_area: float | None = None
    # Lost by merge f2d7b359 (extra='ignore' then dropped them on every save); now pinned
    # by an equality test against the WATCHDOG agenda. A blob saved before that merge
    # holds `building_material` as one scalar bucket, which `_wrap_bare_str` lifts.
    building_material: list[str] | None = None
    energy_rating_match: list[str] | None = None
    min_garden_area: float | None = None
    max_garden_area: float | None = None

    # Tri-state amenities (None = don't care).
    has_balcony: bool | None = None
    has_lift: bool | None = None
    has_parking: bool | None = None
    terrace: bool | None = None
    cellar: bool | None = None
    garage: bool | None = None

    # Enumerated columns. furnished/ownership/condition_match are multi-select;
    # each may carry the `__unknown__` sentinel (NULL or a non-canonical value).
    furnished: list[str] | None = None
    ownership: list[str] | None = None
    # The portal rule's two sides (MS19 + migration 597), compiled by toolkit/filter_compiler.
    portals: list[str] | None = None
    portals_excluded: list[str] | None = None
    portals_excluded_active_only: bool = False
    condition_match: list[str] | None = None

    # Parking lots minimum.
    min_parking_lots: int | None = None

    # RETIRED (condition scoring parked, operator ruling 2026-10-20): kept only so an old
    # saved spec deserialises; any value raises in toolkit/filter_compiler.RETIRED_FILTERS.
    building_condition_level_min: int | None = None
    building_condition_level_max: int | None = None
    apartment_condition_level_min: int | None = None
    apartment_condition_level_max: int | None = None

    # Price-history aggregates (migrations 091 / 093 / 095 / 173).
    # Property-grain columns maintained by the recompute job; the matcher
    # reads them off properties_public, and registry ids match 1:1.
    # `price_change_window_days` (30 / 90 / 365, None = all time) picks
    # which precomputed count column `price_change_count_min` reads.
    # `total_price_change_pct` is signed: negative = total drop of at
    # least that much, positive = total rise. Stored specs predating
    # migration 173 may carry the retired per-direction keys
    # (price_drop_count_min etc.) — Pydantic's extra='ignore' default
    # drops them on load.
    price_change_count_min: int | None = None
    price_change_window_days: Literal[30, 90, 365] | None = None
    total_price_change_pct: float | None = None

    # Phase QUAL — curated-city quality predicates. Browse + Watchdog
    # only; not exposed to the estimation agent.
    city_index_rules: list[dict[str, Any]] | None = None
    min_city_population: int | None = None
    max_city_population: int | None = None
    near_city_proximity: dict[str, Any] | None = None
    # Fast polygon-edge proximity (migration 142). Precomputed columns on
    # properties_public; `>= value`. Compiled as plain `>=` bounds by
    # toolkit/filter_compiler.
    near_pop_5km_min: int | None = None
    near_pop_15km_min: int | None = None
    near_jobs_5km_min: float | None = None
    near_jobs_15km_min: float | None = None
    near_youth_5km_min: float | None = None
    near_youth_15km_min: float | None = None
    near_overall_5km_min: float | None = None
    near_overall_15km_min: float | None = None

    @field_validator(
        "furnished", "ownership", "category_main_in", "building_material", mode="before"
    )
    @classmethod
    def _wrap_bare_str(cls, v: Any) -> Any:
        """Accept a bare string (legacy single-select callers) as [string]."""
        return [v] if isinstance(v, str) else v

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_category_main(cls, data: Any) -> Any:
        """Lift a legacy scalar `category_main` key (specs saved before the
        scalar→multiselect split) onto `category_main_in`, so existing
        watchdogs keep their category constraint instead of silently
        widening to "any category" on load."""
        if not isinstance(data, dict):
            return data
        if "category_main_in" not in data and "category_main" in data:
            legacy = data.get("category_main")
            if legacy is not None:
                data = {
                    **data,
                    "category_main_in": (
                        [legacy] if isinstance(legacy, str) else legacy
                    ),
                }
        return data

    @model_validator(mode="after")
    def _one_area(self) -> "WatchdogFilterSpec":
        one_area(self.bounds, self.circle)
        return self


def _build_match_clauses(
    spec: WatchdogFilterSpec,
) -> tuple[list[str], dict[str, Any]]:
    """Render the filter spec as parameterised WHERE clauses.

    The matcher prepends a watermark / window clause; this helper owns
    the spec-derived part only. Spec-derived clauses come from
    `compile_filter_where(…, PROPERTIES_GRAIN)`; only the served and published
    predicates, the map box and the place chips are rendered here.
    """
    # THE CONSUMER RULE (W5, operator ruling 2026-09-13), unconditional and first.
    # Browse inherits it from `browse_projection` (migration 512); the matcher cannot,
    # because it reads `properties_public` — a DETAIL-by-id surface that deliberately
    # keeps serving an unresolved listing to a direct link. So the ONE definition is
    # rendered here instead, keyed on the property's LOCATION ad
    # (`properties_public.location_listing_ref_id`, migration 636), as browse_projection
    # keys it. Without it a watchdog would fire on a listing nobody can find in Browse,
    # and "matches" would mean two different things.
    # THE PUBLICATION RULE (rule 16, operator ruling 2026-10-23), unconditional and second,
    # for the same reason: browse_projection carries it (migration 669), properties_public
    # does not, so both producers render `toolkit/publication.py` here on the property.
    where: list[str] = [served_location_predicate("l.location_listing_ref_id"),
                        published_property_predicate("l.property_id")]
    params: dict[str, Any] = {}

    # The map area, on the lat/lng properties_public projects off the location ad's
    # point: the predicate Browse's list and both stats RPCs test (rule 16).
    b_where, b_params = area_where(spec.bounds, spec.circle, alias="l")
    where.extend(b_where)
    params.update(b_params)

    if spec.districts:
        # Delegates to the shared builder (`api.location_filter`) so Browse,
        # Stats, the map and the Watchdog can never disagree on what a place
        # chip means (rule 16): `<level>_id = any(codes)`, nothing else.
        d_where, d_params = district_where(spec.districts, alias="l")
        where.extend(d_where)
        params.update(d_params)

    compiled, compiled_params = compile_filter_where(dict(spec), PROPERTIES_GRAIN)
    where.extend(compiled)
    params.update(compiled_params)
    return where, params


# --- CRUD: subscriptions --------------------------------------------------


@dataclass
class SubscriptionRow:
    id: str
    name: str
    filter_spec: dict[str, Any]
    is_active: bool
    created_at: str
    updated_at: str
    notify_kinds: list[str]
    dispatch_count: int


_SUB_COLS = "id, name, filter_spec, is_active, created_at, updated_at, notify_kinds"


def _row_to_sub(row: tuple[Any, ...], dispatch_count: int) -> SubscriptionRow:
    return SubscriptionRow(
        id=str(row[0]),
        name=row[1],
        filter_spec=row[2] or {},
        is_active=bool(row[3]),
        created_at=row[4].isoformat() if row[4] else "",
        updated_at=row[5].isoformat() if row[5] else "",
        notify_kinds=list(row[6]),
        dispatch_count=dispatch_count,
    )


# How far back a watchdog's 'new' looks (program § 3.3); the retraction below reads it too.
NEW_WINDOW = "24 hours"

# VISIBLE (program § 3.6): what an account sees of its alerts, ONE fragment over
# `notification_dispatches d`, carried by every in-app read, count and update (the feed and its
# total, the unread count, mark-all-seen, each watchdog's count) and by W4's push fan-out, claim,
# badge and recall (api/push_delivery.py, by reference). REACHABLE's three arms, each answering
# the same under RLS and on the service role:
#   - not a marked repeat (`duplicate_of`, written by a merge since migration 653);
#   - not about a property the EVENT'S OWN account dismissed (migration 536's active row, probed
#     on its (property_id, account_id) index: the service role bypasses RLS, so the account is
#     named, never left to the caller's policy);
#   - not from a retired watchdog (a delete retires it, F21; its rows stay for analysis).
# And not RETRACTED (operator ruling 2026-10-23, Q5): a 'new' told as newly listed (match_reason
# 'listed', or NULL: every 'new' before migration 735) is hidden exactly when the property it now
# names was PUBLISHED more than NEW_WINDOW before the alert was told. No newly listed one is told so
# (the producer's window, on the same stamp), but a merge re-points alerts to the oldest property, so
# a 'new' the cap released for a duplicate hides itself once the engine merges it; a New match for any other
# reason names an older property by design, and stays. And a 'new' is hidden when the same watchdog
# told an earlier, unretracted 'new' about the property it now names less than NEW_WINDOW before:
# a slice re-tells a property only after it was out for a day (SLICE_BLINK), so two inside the
# window are twins a merge joined (each entry has its own event_ref, so the carrier marks none).
# Derived, no column: it
# survives a split (a detach leaves alerts where they are), and a survivor published less than
# NEW_WINDOW before the alert keeps it (a known residue). The interval is a literal, so every statement
# embedding the fragment keeps its own parameters. A retraction withdraws an alert from attention —
# feed, badge, push — never from a direct tap: the tap path (mark_dispatch_seen, _fetch_dispatch)
# reads REACHABLE, so a push the user was already sent opens the property the alert now names (a
# merge survives a tap). Detection still writes every row — the `reactivated` detector reads prior
# ones — so an undo brings it back intact; a share (property_id NULL) is never dismissed nor
# retracted.
# A share: the event whose kind says so (`shared_<what>`, the change_kind CHECK). It has no trigger.
def is_share_sql(alias: str) -> str:
    return f"starts_with({alias}.change_kind, 'shared_')"


# Who caught the event `d`: a trigger row (migration 785) whose watchdog is not retired. `also`
# narrows it to some sources. A share has no trigger and no property.
def caught_by_sql(also: str = "") -> str:
    return ("EXISTS (SELECT 1 FROM notification_dispatch_triggers nt WHERE nt.dispatch_id = d.id "
            "AND NOT EXISTS (SELECT 1 FROM notification_subscriptions ws "
            f"WHERE ws.id = nt.subscription_id AND ws.retired_at IS NOT NULL){also})")


REACHABLE_SQL = (
    "d.duplicate_of IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM property_dismissals pd "
    "WHERE pd.property_id = d.property_id AND pd.account_id = d.account_id "
    "AND pd.lifted_at IS NULL) "
    f"AND ({is_share_sql('d')} OR {caught_by_sql()})"
)
# A 'new' (`alias`) told as newly listed about a property published before the window.
def _stale_listed_sql(alias: str) -> str:
    return (f"(coalesce({alias}.match_reason, 'listed') = 'listed' AND EXISTS (SELECT 1 FROM properties rp "
            f"WHERE rp.id = {alias}.property_id AND {visible_since_sql('rp')} <= {alias}.dispatched_at - "
            f"interval '{NEW_WINDOW}'))")


RETRACTED_SQL = (
    f"(d.change_kind = 'new' AND ({_stale_listed_sql('d')}"
    # ... or every watchdog that caught it was told an earlier, unretracted 'new' about it inside the window.
    " OR NOT EXISTS (SELECT 1 FROM notification_dispatch_triggers own WHERE own.dispatch_id = d.id"
    " AND NOT EXISTS (SELECT 1 FROM notification_dispatches tw"
    " JOIN notification_dispatch_triggers twt ON twt.dispatch_id = tw.id"
    " AND twt.subscription_id = own.subscription_id"
    " WHERE tw.account_id = d.account_id"
    " AND tw.change_kind = 'new' AND tw.property_id = d.property_id AND tw.duplicate_of IS NULL"
    f" AND tw.dispatched_at < d.dispatched_at AND tw.dispatched_at > d.dispatched_at - interval '{NEW_WINDOW}'"
    f" AND NOT {_stale_listed_sql('tw')}))))"
)
VISIBLE_SQL = f"{REACHABLE_SQL} AND NOT {RETRACTED_SQL}"


def list_subscriptions(
    conn: "psycopg.Connection",
    *,
    include_inactive: bool = True,
) -> list[dict[str, Any]]:
    # A retired watchdog (deleted, F21) leaves the list; its rows stay, hidden by VISIBLE_SQL.
    where = "WHERE retired_at IS NULL" + ("" if include_inactive else " AND is_active = true")
    sql = (
        f"SELECT {_SUB_COLS}, "
        "  (SELECT count(*) FROM notification_dispatches d "
        f"     WHERE {caught_by_sql(' AND nt.subscription_id = notification_subscriptions.id')} "
        f"    AND {VISIBLE_SQL}) AS dispatch_count "
        "FROM notification_subscriptions "
        f"{where} "
        "ORDER BY created_at DESC"
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return [_row_to_sub(r[:-1], int(r[-1] or 0)).__dict__ for r in rows]


def get_subscription(
    conn: "psycopg.Connection", subscription_id: str,
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_SUB_COLS}, "
            "  (SELECT count(*) FROM notification_dispatches d "
            f"    WHERE {caught_by_sql(' AND nt.subscription_id = %s')} AND {VISIBLE_SQL}) AS dispatch_count "
            "FROM notification_subscriptions WHERE id = %s AND retired_at IS NULL",
            (subscription_id, subscription_id),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return _row_to_sub(row[:-1], int(row[-1] or 0)).__dict__


def _refuse_unrenderable(spec: WatchdogFilterSpec | None) -> None:
    """422 for a spec the matcher's one compiler refuses (a retired filter, an agenda violation): stored, it would mute its
    watchdog every pass. Here, not at a route, so every caller of a write gets it."""
    if spec is None:
        return
    try:
        check_filter_spec(spec)
    except SPEC_REJECTIONS as exc:
        raise HTTPException(status_code=422, detail=f"filter_spec: {exc}") from exc


def create_subscription(
    conn: "psycopg.Connection",
    *,
    name: str,
    filter_spec: WatchdogFilterSpec,
    is_active: bool = True,
    notify_kinds: list[str] | None = None,
    account_id: uuid.UUID | str,
) -> dict[str, Any]:
    # account_id is NOT NULL (migration 364) and REQUIRED here (no default): the
    # route resolves exactly one via tenant_pool.require_account_id, which 400s
    # when the caller has none, so this INSERT can never bind a silent NULL.
    # notify_kinds left unnamed takes the column default (migration 735).
    _refuse_unrenderable(filter_spec)
    kinds = (notify_kinds,) if notify_kinds is not None else ()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO notification_subscriptions "
            "  (name, filter_spec, is_active, account_id, notify_kinds) "
            f"VALUES (%s, %s::jsonb, %s, %s, {'%s' if kinds else 'DEFAULT'}) RETURNING id",
            (
                name,
                json.dumps(filter_spec.model_dump()),
                is_active,
                account_id,
                *kinds,
            ),
        )
        row = cur.fetchone()
    assert row is not None
    return get_subscription(conn, str(row[0])) or {}


def update_subscription(
    conn: "psycopg.Connection",
    subscription_id: str,
    *,
    name: str | None = None,
    filter_spec: WatchdogFilterSpec | None = None,
    is_active: bool | None = None,
    notify_kinds: list[str] | None = None,
) -> dict[str, Any] | None:
    _refuse_unrenderable(filter_spec)
    sets: list[str] = []
    params: list[Any] = []
    if name is not None:
        sets.append("name = %s")
        params.append(name)
    if filter_spec is not None:
        sets.append("filter_spec = %s::jsonb")
        params.append(json.dumps(filter_spec.model_dump()))
    if is_active is not None:
        sets.append("is_active = %s")
        params.append(is_active)
    if notify_kinds is not None:
        sets.append("notify_kinds = %s")
        params.append(notify_kinds)
    if not sets:
        return get_subscription(conn, subscription_id)
    params.append(subscription_id)
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE notification_subscriptions SET {', '.join(sets)} "
            "WHERE id = %s AND retired_at IS NULL",
            params,
        )
        if cur.rowcount == 0:
            return None
    return get_subscription(conn, subscription_id)


def delete_subscription(
    conn: "psycopg.Connection", subscription_id: str,
) -> bool:
    """Retire, never delete (F21; program § 3.2): the watchdog stops matching (the producers
    read `retired_at IS NULL`), leaves list and get, and its alerts leave every read through
    VISIBLE_SQL while the rows stay for analysis — the FK's cascade no longer erases them. True
    when a live watchdog was retired; a missing or already retired one is the route's 404."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE notification_subscriptions SET retired_at = now(), is_active = false "
            "WHERE id = %s AND retired_at IS NULL",
            (subscription_id,),
        )
        return cur.rowcount > 0


def new_subscription_undo_check(
    conn: "psycopg.Connection", subscription_id: str, applied_at: datetime,
) -> tuple[str | None, int]:
    """Why Undo may not retire the watchdog a proposal created, in the user's words, or None; and how many alerts it has told."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT retired_at, updated_at, "
            f"  (SELECT count(*) FROM notification_dispatches d WHERE {caught_by_sql(' AND nt.subscription_id = %s')} "
            f"    AND {VISIBLE_SQL}) "
            "FROM notification_subscriptions WHERE id = %s",
            (subscription_id, subscription_id),
        )
        row = cur.fetchone()
    if row is None or row[0] is not None:
        return "You already deleted this watchdog.", 0
    if row[1] != applied_at:
        return "You changed this watchdog, so Undo leaves it to you.", 0
    return None, int(row[2])


def undo_new_subscription(conn: "psycopg.Connection", subscription_id: str, applied_at: datetime) -> None:
    """Retire the watchdog a proposal created, or 409 with why not; the row lock stops an edit landing between the two."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM notification_subscriptions WHERE id = %s FOR UPDATE", (subscription_id,))
    refusal, _ = new_subscription_undo_check(conn, subscription_id, applied_at)
    if refusal:
        raise HTTPException(409, refusal)
    delete_subscription(conn, subscription_id)


# --- dispatches (the notification feed) -----------------------------------


# EVERY column here reads an owner-rights view (`listings_public`; the place and
# the MF yield `properties_public`), never `listings` — and that is a FIX, not a style
# choice. This feed runs on the tenant pool, i.e. under
# `SET LOCAL ROLE authenticated`, and `listings` has carried RLS with NO POLICY
# since migration 001: under that role the table is empty, so the LEFT JOIN this
# projection used to sit on matched nothing and every one of these columns
# arrived NULL in the feed. `listings_public` is an owner-rights view
# over the same rows with no WHERE of its own (migration 494), so it returns
# exactly what a BYPASSRLS reader always saw here and what the browser role never
# did. The two views are also the only way this query can reach a resolved location:
# migration 501 revoked `listing_location` from `authenticated`, which is the
# same reason pipeline_board_public reads its label off properties_public.
#
# `display_label` is the ONE place string (migration 503). It replaced the
# `locality, district` pair the feed used to ship, which the SPA fell back
# through as `locality ?? district` while the extension fell back the other way
# — two surfaces naming the same listing two different places. It is the
# PROPERTY's (ruling R5): a dispatch is property-grain (rule 16), so the feed
# names the place its property page, Browse and the map name, its location ad's.
_LISTING_PROJECTION = (
    "lp.category_main, lp.category_type, lp.price_czk, "
    "lp.price_unit, lp.area_m2, lp.disposition, lp.subtype, "
    "pp.display_label, "
    "lp.is_active, lp.first_seen_at, lp.last_seen_at, "
    "lp.source, lp.source_url, "
    # MF is property-grain, like the dispatch itself (rule 16): the feed shows
    # the number the matcher filtered on, off the same properties_public row.
    "pp.mf_gross_yield_pct"
)

# The unified feed projection + FROM, shared by list_dispatches + _fetch_dispatch
# so the two never diverge. `triggers` lists who caught a detector's event (empty on a share).
# `share_kind` says what a share opens, read off its change_kind (`shared_<collection|pipeline|
# dashboard>`, migration 652; a share is the event with no property); `share_ref` its id: the
# pipeline owner (the actor), else event_ref (the collection id, the dashboard id).
# A share stores no text (F17, R11; `message` dropped by migration 656): the bell's sentence is the
# SPA's, from `actor_email` (the sharer, through share_party_emails() exactly as
# api/shares.party_label spells it, so it is NULL once no share joins the two accounts, unless the
# sharer stands in the reader's own delegated-edit ledger: that arm keeps an actor's address for the
# owner after a revoke, migration 641; a detector's row has no actor and never calls it),
# `share_name` (the collection's or dashboard's live name, NULL once the caller cannot read it) and
# `share_mode` (a pipeline share's mode, its event_ref).
# Who caught the event, first source first: the row's grey line. A retired watchdog is left out, as
# caught_by_sql leaves it out; a name is NULL once the caller cannot read its source.
_TRIGGERS_SQL = (
    "(SELECT coalesce(jsonb_agg(jsonb_build_object("
    "'kind', CASE WHEN nt.subscription_id IS NULL THEN 'collection_monitor' ELSE 'watchdog' END, "
    "'id', coalesce(nt.subscription_id::text, nt.collection_id::text), "
    "'name', coalesce(ts.name, tc.name)) ORDER BY nt.created_at, nt.subscription_id, nt.collection_id), "
    "'[]'::jsonb) "
    "FROM notification_dispatch_triggers nt "
    "LEFT JOIN notification_subscriptions ts ON ts.id = nt.subscription_id "
    "LEFT JOIN collections tc ON tc.id = nt.collection_id "
    "WHERE nt.dispatch_id = d.id AND ts.retired_at IS NULL)"
)

_DISPATCH_SELECT = (
    "d.id, "
    f"{_TRIGGERS_SQL} AS triggers, "
    "d.listing_id, d.property_id, d.change_kind, "
    f"CASE WHEN {is_share_sql('d')} THEN split_part(d.change_kind, '_', 2) END AS share_kind, "
    "CASE d.change_kind WHEN 'shared_pipeline' THEN d.actor_account_id::text "
    "  WHEN 'shared_collection' THEN d.event_ref "
    "  WHEN 'shared_dashboard' THEN d.event_ref END AS share_ref, "
    "CASE WHEN d.actor_account_id IS NOT NULL THEN "
    "  (SELECT e.email FROM share_party_emails() e WHERE e.account_id = d.actor_account_id) END AS actor_email, "
    "CASE d.change_kind "
    "  WHEN 'shared_collection' THEN (SELECT sc.name FROM collections sc WHERE sc.id::text = d.event_ref) "
    "  WHEN 'shared_dashboard' THEN (SELECT sd.name FROM stats_dashboards sd WHERE sd.id::text = d.event_ref) "
    "  END AS share_name, "
    "CASE WHEN d.change_kind = 'shared_pipeline' THEN d.event_ref END AS share_mode, "
    "d.dispatched_at, d.seen_at, "
    "d.trigger_price_czk, d.prev_price_czk, d.match_reason, "
    f"{_LISTING_PROJECTION}"
)

_DISPATCH_FROM = (
    "FROM notification_dispatches d "
    # Surrogate join (R2): Phase A4's backfill gave every historical dispatch its
    # listing_id before migration 656 dropped the legacy sreality_id, so no row loses
    # its listing fields here. A plain equality keeps this an index lookup.
    # ONE join, to the VIEW: the bare `listings` join it replaced was invisible to
    # the tenant role (RLS, no policy) — see _LISTING_PROJECTION.
    "LEFT JOIN listings_public lp ON lp.id = d.listing_id "
    "LEFT JOIN properties_public pp ON pp.property_id = d.property_id "
)


_WHOLE_SOURCE: dict[str, str] = {
    "watchdog": caught_by_sql(" AND nt.subscription_id IS NOT NULL"),
    "collection_monitor": caught_by_sql(" AND nt.collection_id IS NOT NULL"),
    "share": is_share_sql("d"),
}


@dataclass(frozen=True)
class FeedFilter:
    """Which of the caller's visible alerts a feed statement touches: the ONE filter of the list and
    of mark-all-seen, so the button marks exactly the rows the list shows. Where an alert comes FROM
    is one question with three answers that add up (a whole source, named watchdogs, named
    collections: OR); which events (`change_kind`) and unread narrow it (AND). Empty = no constraint.
    A named collection means its monitor's events, never the share that announced it."""

    source_kind: tuple[SourceKind, ...] = ()
    subscription_id: tuple[uuid.UUID, ...] = ()
    collection_id: tuple[int, ...] = ()
    change_kind: tuple[WatchdogKind, ...] = ()
    seen: Literal["all", "unseen"] = "all"

    def where(self) -> tuple[str, dict[str, Any]]:
        """`(sql, params)` over `notification_dispatches d`, VISIBLE_SQL first."""
        clauses = [VISIBLE_SQL]
        params: dict[str, Any] = {}
        origin: list[str] = []
        origin += [_WHOLE_SOURCE[kind] for kind in self.source_kind]
        if self.subscription_id:
            origin.append(caught_by_sql(" AND nt.subscription_id = ANY(%(subscription_id)s::uuid[])"))
            params["subscription_id"] = [str(i) for i in self.subscription_id]
        if self.collection_id:
            origin.append(caught_by_sql(" AND nt.collection_id = ANY(%(collection_id)s::bigint[])"))
            params["collection_id"] = list(self.collection_id)
        if origin:
            clauses.append(f"({' OR '.join(origin)})")
        if self.change_kind:
            clauses.append("d.change_kind = ANY(%(change_kind)s::text[])")
            params["change_kind"] = list(self.change_kind)
        if self.seen == "unseen":
            clauses.append("d.seen_at IS NULL")
        return " AND ".join(clauses), params


EVERY_ALERT = FeedFilter()


def list_dispatches(
    conn: "psycopg.Connection",
    feed: FeedFilter = EVERY_ALERT,
    *,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """One page of the feed, newest first, one row per dispatch, KEYSET-paginated on
    (dispatched_at, id): the feed grows under the producers, and an offset would shift as new
    dispatches prepend. `next_cursor` is None on the last page."""
    where, params = feed.where()
    if cursor is not None:
        c_ts, c_id = decode_cursor(cursor)
        where += " AND (d.dispatched_at, d.id) < (%(c_ts)s::timestamptz, %(c_id)s::uuid)"
        params |= {"c_ts": c_ts, "c_id": c_id}
    sql = (
        f"SELECT {_DISPATCH_SELECT} "
        f"{_DISPATCH_FROM}"
        f"WHERE {where} "
        "ORDER BY d.dispatched_at DESC, d.id DESC "
        "LIMIT %(limit)s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, {**params, "limit": limit})
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []

    next_cursor: str | None = None
    if len(rows) == limit and rows:
        last = rows[-1]
        next_cursor = encode_cursor([last[cols.index("dispatched_at")].isoformat(), str(last[cols.index("id")])])
    return {"data": [_dispatch_row_to_dict(cols, r) for r in rows], "next_cursor": next_cursor}


def _dispatch_row_to_dict(cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
    out: dict[str, Any] = dict(zip(cols, row))
    for k in ("dispatched_at", "seen_at", "first_seen_at", "last_seen_at"):
        v = out.get(k)
        if isinstance(v, datetime):
            out[k] = v.isoformat()
    if "id" in out and out["id"] is not None:
        out["id"] = str(out["id"])
    if out.get("area_m2") is not None:
        out["area_m2"] = float(out["area_m2"])
    if out.get("mf_gross_yield_pct") is not None:
        out["mf_gross_yield_pct"] = float(out["mf_gross_yield_pct"])
    return out


# The row a tap on `dispatch_id` stands for: itself, or, for a row a merge marked a duplicate, the
# row it duplicates (the survivor's, which the carrier keeps flat: one hop). Under RLS a foreign id
# resolves to nothing.
_RESOLVE_DISPATCH_SQL = (
    "SELECT coalesce(d.duplicate_of, d.id) FROM notification_dispatches d WHERE d.id = %s"
)


def mark_dispatch_seen(
    conn: "psycopg.Connection", dispatch_id: str,
) -> dict[str, Any] | None:
    """Mark one reachable dispatch seen and return it. An id a merge later marked a duplicate
    resolves to the row it duplicates first, which is the one stamped and returned, so a tap on an
    old push lands on the survivor's alert; None (the route's 404) when the resolved row is missing
    or unreachable (REACHABLE_SQL: a retracted alert still opens)."""
    with conn.cursor() as cur:
        cur.execute(_RESOLVE_DISPATCH_SQL, (dispatch_id,))
        row = cur.fetchone()
        if row is None:
            return None
        target = str(row[0])
        cur.execute(
            "UPDATE notification_dispatches d SET seen_at = now() "
            f"WHERE d.id = %s AND d.seen_at IS NULL AND {REACHABLE_SQL}",
            (target,),
        )
    return _fetch_dispatch(conn, target)


def _fetch_dispatch(
    conn: "psycopg.Connection", dispatch_id: str,
) -> dict[str, Any] | None:
    sql = (
        f"SELECT {_DISPATCH_SELECT} "
        f"{_DISPATCH_FROM}"
        f"WHERE d.id = %s AND {REACHABLE_SQL}"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (dispatch_id,))
        row = cur.fetchone()
        cols = [d[0] for d in cur.description] if cur.description else []
    if row is None:
        return None
    return _dispatch_row_to_dict(cols, row)


def get_unread_count(conn: "psycopg.Connection") -> dict[str, int]:
    """The one unread number (bell and badge): the caller's visible unseen dispatches."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM notification_dispatches d "
            f"WHERE d.seen_at IS NULL AND {VISIBLE_SQL}"
        )
        row = cur.fetchone()
    return {"unread_count": int(row[0]) if row else 0}


def mark_all_seen(conn: "psycopg.Connection", feed: FeedFilter = EVERY_ALERT) -> int:
    """Mark seen every unseen dispatch the feed shows under `feed`.

    A hidden dispatch (VISIBLE_SQL: a repeat, a dismissed property's, a retired watchdog's, a
    retracted 'new') keeps its unseen state, so a dismissal undone brings it back unread.
    """
    where, params = feed.where()
    with conn.cursor() as cur:
        # Many rows a merge may be re-pointing: behind the merge, never interleaved with it.
        cur.execute(NOTIFICATION_EVENTS_SHARED_LOCK_SQL)
        cur.execute(
            f"UPDATE notification_dispatches d SET seen_at = now() WHERE d.seen_at IS NULL AND {where}",
            params,
        )
        return cur.rowcount or 0


# --- producers (the worker's notifications lane; program § 3.3) -----------
#
# Two detecting producers, one clock: the realtime worker's `notifications` lane runs `match_once`
# (step watchdog_new), `match_changes_once` (price) and `match_lifecycle_once` (lifecycle) every
# 300 s, each step on its own connection; nothing else calls them (W2b deleted the API's
# matcher_loop). Price and lifecycle run one detector per kind for both the watchdog and the
# collection monitor (`_Source`). Every INSERT ends in ON_EVENT_CONFLICT, the one identity
# (EVENT_IDENTITY, migration 653), so a re-run or a deploy overlap's second worker writes a
# union, never a duplicate. `event_ref` (migration 652) is the discriminator within (source, kind, property);
# each producer's equals what 652 backfilled from the pre-W3 key on the rows written before it
# (tests/api/test_notifications.py renders and pins both), so no event already told re-fires.
# A watchdog tells a property only once it is PUBLISHED (`_build_match_clauses`;
# toolkit/publication.py, migrations 668/747: stamped by the maintenance pass), as Browse
# serves it; that rule replaced the images-first gate 'new' was held by. The collection monitor
# does not: a change on a property the user curated is not its first appearance.

# How far back each producer looks (program § 3.3, ruling R6 (a)); NEW_WINDOW sits above with the
# fragment that also reads it. A watchdog tells only what became visible after its `active_since`
# ('new') or changed after it (every other kind); a collection no earlier than `monitor_since`.
PRICE_WINDOW = "7 days"
MONITOR_WINDOW = "7 days"
# 'Left the market' only once the property has stayed gone this long (F14): the delist pipeline's
# effective dwell, so a portal blink sends neither 'Left the market' nor, later, 'Back on the market'.
INACTIVE_DWELL = "24 hours"
# One producer statement past this is cancelled and fails its watchdog (or its step) instead of
# holding a pass. The heaviest measured, a broad watchdog's price statement over 7 days of
# canonical steps, read 1.4 s (2026-10-21).
PRODUCER_STATEMENT_TIMEOUT = "120s"
# What a stored spec fails with deterministically: the model's ValidationError (a ValueError) and
# the one compiler's ValueError / LookupError. The write routes refuse such a spec (422); a stored
# one is counted `subscriptions_invalid`, never a statement failure.
SPEC_REJECTIONS: tuple[type[Exception], ...] = (ValueError, LookupError)


def check_filter_spec(spec: "WatchdogFilterSpec") -> None:
    """Raise what the matcher would raise for this spec (one of SPEC_REJECTIONS), else nothing."""
    _build_match_clauses(spec)


def _commit_one(conn: "psycopg.Connection", sql: str, params: dict[str, Any]) -> int:
    """One producer statement in its own transaction under the bound, committed at once: the KEY
    SHARE locks its INSERT takes on the properties it dispatches last one statement, never a whole
    step, so a merge (autodedup's 5 s lock_timeout) never waits on a producer. SET LOCAL, never a
    session SET: connect() is the transaction-mode pooler, where a session GUC leaks to others.

    The notification-events lock, SHARED, as its own statement before the INSERT (the protocol is
    toolkit.property_carriers'): the identity includes property_id, which a merge changes, so the
    INSERT's snapshot must come after any merge holding the lock has committed, and a merge that
    comes second must wait for this commit and mark the twin it then sees."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"SET LOCAL statement_timeout = '{PRODUCER_STATEMENT_TIMEOUT}'")
        cur.execute(NOTIFICATION_EVENTS_SHARED_LOCK_SQL)
        cur.execute(sql, params)
        if cur.description is None:
            return cur.rowcount or 0
        row = cur.fetchone()
        return int(row[0]) if row else 0


# Every producer statement ends the same way (ruling 2026-12-21): its CTE `told` names who is told
# what (`source_id`, `account_id`, then _EVENT_COLUMNS), `events` writes each event once
# (ON_EVENT_CONFLICT: an event another source already told is not written again) and `triggers` adds
# the source to the event's row, the earliest one not a marked repeat, written by this statement or
# before it. The statement answers the number of events it wrote.
_EVENT_COLUMNS = (
    "account_id, property_id, listing_id, change_kind, trigger_price_czk, prev_price_czk, event_ref, "
    "match_reason"
)
_SAME_EVENT = (
    "{x}.account_id = t.account_id AND {x}.change_kind = t.change_kind "
    "AND {x}.property_id = t.property_id AND {x}.event_ref IS NOT DISTINCT FROM t.event_ref"
)
_TOLD_COUNT = " SELECT (SELECT count(*) FROM events)"


def _tell(column: str) -> str:
    """The `events` and `triggers` CTEs of a statement whose `told` tells the sources that
    `column` names on the trigger row."""
    return (
        "events AS ("
        f"  INSERT INTO notification_dispatches ({_EVENT_COLUMNS}) "
        "  SELECT " + ", ".join(f"t.{c}" for c in _EVENT_COLUMNS.split(", "))
        # Told already (an unmarked row of the same event, whatever index knows it): not written again.
        + " FROM told t WHERE NOT EXISTS (SELECT 1 FROM notification_dispatches d "
        f"WHERE {_SAME_EVENT.format(x='d')} AND d.actor_account_id IS NULL AND d.duplicate_of IS NULL) "
        f"{ON_EVENT_CONFLICT} "
        "  RETURNING id, account_id, change_kind, property_id, event_ref, dispatched_at"
        "), "
        "triggers AS ("
        f"  INSERT INTO notification_dispatch_triggers (dispatch_id, account_id, {column}) "
        "  SELECT lead.id, t.account_id, t.source_id FROM told t CROSS JOIN LATERAL ("
        "    SELECT x.id FROM ("
        f"      SELECT e.id, e.dispatched_at FROM events e WHERE {_SAME_EVENT.format(x='e')} "
        "      UNION ALL "
        "      SELECT d.id, d.dispatched_at FROM notification_dispatches d "
        f"      WHERE {_SAME_EVENT.format(x='d')} AND d.actor_account_id IS NULL AND d.duplicate_of IS NULL"
        "    ) x ORDER BY x.dispatched_at, x.id LIMIT 1) lead "
        # WHERE true: after a join, the parser would read ON CONFLICT as the join's ON.
        "  WHERE true ON CONFLICT (dispatch_id, subscription_id, collection_id) DO NOTHING RETURNING 1"
        ")"
    )


# The account a watchdog's events are its own account's.
_WATCHDOG_ACCOUNT = "(SELECT ws.account_id FROM notification_subscriptions ws WHERE ws.id = %(subscription_id)s::uuid)"
_TELL_WATCHDOG = _tell("subscription_id")


# The watchdogs a step serves: switched on, not retired (migration 652; deleting a watchdog retires
# it, `delete_subscription`) and telling at least one of the step's kinds (migration 735), each
# with the kinds it tells.
_LIVE_WATCHDOGS_SQL = (
    "SELECT id, filter_spec, active_since, notify_kinds FROM notification_subscriptions "
    "WHERE is_active = true AND retired_at IS NULL AND notify_kinds && %s::text[]"
)


def _live_watchdogs(conn: "psycopg.Connection", kinds: tuple[str, ...]) -> list[tuple[Any, ...]]:
    with conn.cursor() as cur:
        cur.execute(_LIVE_WATCHDOGS_SQL, (list(kinds),))
        return cur.fetchall()


@dataclass
class _Tally:
    """One producer's per-watchdog outcome: a spec the matcher refuses is `invalid` (the same every
    pass), a statement that raised is `failed` (the lane reddens its step for it)."""
    evaluated: int
    invalid: int = 0
    failed: int = 0
    inserted: int = 0

    def stats(self, inserted_key: str) -> dict[str, int]:
        return {"subscriptions_evaluated": self.evaluated,
                "subscriptions_invalid": self.invalid,
                "subscriptions_failed": self.failed,
                inserted_key: self.inserted}


def _insert_per_watchdog(
    conn: "psycopg.Connection", tally: _Tally, sub_id: Any, raw_spec: Any, statements: list[str],
    params: dict[str, Any], *, label: str,
) -> None:
    """One watchdog's INSERTs (`{where}` in each = its spec), each committed on its own
    (`_commit_one`) in order, so one failing watchdog rolls back alone and the others still match."""
    try:
        where, spec_params = _build_match_clauses(WatchdogFilterSpec(**(raw_spec or {})))
    except SPEC_REJECTIONS as exc:
        LOG.warning("%s: subscription %s has a spec the matcher refuses: %s", label, sub_id, exc)
        tally.invalid += 1
        return
    try:
        for sql in statements:
            tally.inserted += _commit_one(
                conn, sql.replace("{where}", " AND ".join(where)),
                {**spec_params, **params, "subscription_id": str(sub_id)},
            )
    except Exception as exc:  # noqa: BLE001 — isolate one sub, keep loop alive
        LOG.exception("%s: subscription %s failed, skipping: %s", label, sub_id, exc)
        tally.failed += 1


# --- step watchdog_new: a watchdog's slice and its New matches (migration 735) ---------------
#
# A watchdog telling 'new' keeps its SLICE (GLOSSARY.md: Watchdog): the properties on the market its
# spec matches now (`{where}` over properties_public, rule 16, and `is_active`), as members of
# watchdog_slice_members. Each pass diffs the slice against them: a property not a member ENTERS, a
# member no longer in it LEAVES (never told, ruling Q15). An entry is ONE alert named by its cause:
# Back on the market when the property returned to the market since the last pass (its own kind,
# migration 754, told when the watchdog tells it), else a New match (ruling Q2 (b), Q12: newly
# listed, a price change, a new ad, an ad's facts, its place), told with the reason it names.
# Neither is told when
#   - it is back within SLICE_BLINK of leaving: a portal blink, a re-resolved place or a price
#     bouncing across a cap re-enters silently, and what changed while it was out is never told;
#   - it is the merge survivor of a member, or an ad was detached from a member within SLICE_BLINK
#     (a split or an engine undo): the slice was already showing it;
#   - nothing about the property changed since the last pass (no reason in MATCH_REASONS): the
#     canonical ad switched, or a city index, the rent map or a proximity was revised. Only a spec
#     with a Velocity filter tells such an entry (`_always_told`, ruling Q11), as 'other'.
# A start (created, switched on, edited: `active_since`) takes the slice afresh, silently, telling
# only what was published after the start, as the matcher before the slice did (R6 (a)).

# A property back in the slice within this of leaving re-enters silently; a member gone longer is
# forgotten, so its next entry is a New match again. The delist pipeline's dwell (INACTIVE_DWELL).
SLICE_BLINK = "24 hours"
# How far before the last pass a change still names an entry's reason: a change is stamped when it is
# fetched and reaches the slice once its write commits and the rollup has run (30 s, dirty-set).
SLICE_SETTLE = timedelta(minutes=30)
# An entry with no reason is no market event, so it is not told (#2574): the canonical ad switching
# moves a property's price, area or category with nothing changed on the market. The one exception
# is a spec with a Velocity filter, where time passing brings a property in (Q11, the operator's
# addition): such an entry cannot be told apart, so every one is told.
_VELOCITY_FIELDS = frozenset(
    k for k, f in REGISTRY.items() if f.category == CATEGORY_VELOCITY) & set(WatchdogFilterSpec.model_fields)


def _always_told(spec: WatchdogFilterSpec) -> bool:
    """Whether every entry into this spec's slice is a New match, a change seen or not."""
    return any(value not in (None, [], {}) for field, value in spec if field in _VELOCITY_FIELDS)


# The slice: `l` is properties_public, `listing_id` its canonical advert (migration 561).
_SLICE_CTE = (
    "slice AS ("
    "  SELECT l.property_id, l.listing_id, l.price_czk FROM properties_public l "
    "  WHERE l.is_active AND {where}"
    ")"
)
# A New match's event_ref: the epoch second its pass (`match_once`) began at, one for every watchdog
# of the pass, so each entry is its own event and two watchdogs a property enters together tell one.
_ENTRY_REF = "%(entry_ref)s::text"
# Back on the market's event_ref, for every producer: the epoch of the property's return.
_RETURN_REF = "floor(extract(epoch FROM {at}))::bigint::text"
# The pass's lock: one row per watchdog, made sure of by its first pass; a pass holds it FOR UPDATE,
# and a second (a deploy overlap's other worker) skips the watchdog. Each later statement reads a
# fresh snapshot, so a pass that waited on the row's insert sees the members the first one wrote.
_SLICE_ENSURE_SQL = (
    "INSERT INTO watchdog_slices (subscription_id, started_at) "
    "VALUES (%(subscription_id)s, %(active_since)s) ON CONFLICT (subscription_id) DO NOTHING"
)
_SLICE_LOCK_SQL = (
    "SELECT started_at, sliced_at FROM watchdog_slices "
    "WHERE subscription_id = %(subscription_id)s FOR UPDATE SKIP LOCKED"
)
_SLICE_RESTART_SQL = "DELETE FROM watchdog_slice_members WHERE subscription_id = %(subscription_id)s"

# A start: every property in the slice becomes a member. Told: one published inside NEW_WINDOW and
# after the start (`toolkit/publication.py`; held while unpublished), unless this watchdog already told it a 'new' since the start (the
# matcher before the slice wrote no event_ref).
_SLICE_SEED_SQL = (
    f"WITH {_SLICE_CTE}, "
    "entered AS ("
    "  INSERT INTO watchdog_slice_members (subscription_id, property_id, entered_at) "
    "  SELECT %(subscription_id)s, s.property_id, now() FROM slice s RETURNING 1"
    "), "
    "told AS ("
    f"  SELECT %(subscription_id)s::uuid AS source_id, {_WATCHDOG_ACCOUNT} AS account_id, s.property_id, "
    "         s.listing_id, 'new' AS change_kind, s.price_czk AS trigger_price_czk, "
    f"         NULL::integer AS prev_price_czk, {_ENTRY_REF} AS event_ref, 'listed' AS match_reason "
    "  FROM slice s JOIN properties p ON p.id = s.property_id "
    f"  WHERE {visible_since_sql('p')} > now() - %(new_window)s::interval "
    f"   AND {visible_since_sql('p')} > %(active_since)s::timestamptz "
    "    AND NOT EXISTS (SELECT 1 FROM notification_dispatch_triggers nt "
    "      JOIN notification_dispatches d ON d.id = nt.dispatch_id "
    "      WHERE nt.subscription_id = %(subscription_id)s::uuid "
    "        AND d.property_id = s.property_id AND d.change_kind = 'new' AND d.duplicate_of IS NULL "
    "        AND nt.created_at >= %(active_since)s::timestamptz)"
    "), "
    f"{_TELL_WATCHDOG}, "
    "stamped AS ("
    "  UPDATE watchdog_slices SET started_at = %(active_since)s, sliced_at = now() "
    "  WHERE subscription_id = %(subscription_id)s RETURNING 1"
    ")"
    f"{_TOLD_COUNT}"
)

# Why an entry entered, of what changed about the property since `since` (the last pass, less
# SLICE_SETTLE), in MATCH_REASONS order: published inside NEW_WINDOW or since (a filter on
# data filled in later, a place resolved or a proximity computed within the hour, lets a new property
# in after its publication); its
# canonical advert's price step (`listing_price_steps`, migration 559, as the price step reads it);
# an ad on a portal the property had none on; an ad's content (`last_change_at`, the newest
# snapshot), a new ad, a merge into it, or a re-resolved place. NULL: nothing (time passed, or our own
# data was revised).
_SINCE = "%(since)s::timestamptz"
_ENTRY_SIGNAL = (
    "CASE "
    f"  WHEN {visible_since_sql('p')} > now() - %(new_window)s::interval "
    f"    OR {visible_since_sql('p')} > {_SINCE} THEN 'listed' "
    "  WHEN st.price_czk IS NOT NULL THEN 'price' "
    "  WHEN EXISTS (SELECT 1 FROM listings c WHERE c.property_id = p.id "
    f"               AND c.first_seen_at > {_SINCE} "
    "               AND NOT EXISTS (SELECT 1 FROM listings o WHERE o.property_id = p.id "
    f"                               AND o.source = c.source AND o.first_seen_at <= {_SINCE})) "
    "   AND EXISTS (SELECT 1 FROM listings o WHERE o.property_id = p.id "
    f"               AND o.first_seen_at <= {_SINCE}) THEN 'portal' "
    f"  WHEN p.last_change_at > {_SINCE} "
    "    OR EXISTS (SELECT 1 FROM listings c WHERE c.property_id = p.id "
    f"               AND c.first_seen_at > {_SINCE}) "
    "    OR EXISTS (SELECT 1 FROM properties x WHERE x.merged_into = p.id "
    f"               AND x.merged_at > {_SINCE}) "
    "    OR EXISTS (SELECT 1 FROM listings c JOIN listing_location ll ON ll.listing_id = c.id "
    f"               WHERE c.property_id = p.id AND ll.resolved_at > {_SINCE}) THEN 'changed' "
    "END"
)

# A later pass: the diff. The four writes touch disjoint member rows (a stayer is untouched, a leaver
# is stamped, one gone past SLICE_BLINK is forgotten, an entrant is upserted), so one statement
# carries them, the alerts and the stamp.
_SLICE_PASS_SQL = (
    f"WITH {_SLICE_CTE}, "
    "members AS ("
    "  SELECT w.property_id, w.entered_at, w.left_at FROM watchdog_slice_members w "
    "  WHERE w.subscription_id = %(subscription_id)s::uuid"
    "), "
    "entering AS ("
    "  SELECT s.property_id, s.listing_id, s.price_czk, "
    "         coalesce(w.left_at > now() - %(blink)s::interval, false) AS blinked "
    "  FROM slice s LEFT JOIN members w ON w.property_id = s.property_id "
    "  WHERE w.property_id IS NULL OR w.left_at IS NOT NULL"
    "), "
    "left_now AS ("
    "  UPDATE watchdog_slice_members w SET left_at = now() "
    "  WHERE w.subscription_id = %(subscription_id)s::uuid AND w.left_at IS NULL "
    "    AND NOT EXISTS (SELECT 1 FROM slice s WHERE s.property_id = w.property_id) RETURNING 1"
    "), "
    "forgotten AS ("
    "  DELETE FROM watchdog_slice_members w "
    "  WHERE w.subscription_id = %(subscription_id)s::uuid AND w.left_at <= now() - %(blink)s::interval "
    "    AND NOT EXISTS (SELECT 1 FROM slice s WHERE s.property_id = w.property_id) RETURNING 1"
    "), "
    "entered AS ("
    "  INSERT INTO watchdog_slice_members (subscription_id, property_id, entered_at) "
    "  SELECT %(subscription_id)s, e.property_id, now() FROM entering e "
    "  ON CONFLICT (subscription_id, property_id) "
    "  DO UPDATE SET entered_at = excluded.entered_at, left_at = NULL RETURNING 1"
    "), "
    "told AS ("
    f"  SELECT %(subscription_id)s::uuid AS source_id, {_WATCHDOG_ACCOUNT} AS account_id, e.property_id, "
    "         e.listing_id, "
    "         CASE WHEN back.told THEN 'reactivated' ELSE 'new' END AS change_kind, "
    "         CASE WHEN back.told THEN NULL WHEN sig.reason = 'price' THEN st.price_czk ELSE e.price_czk END "
    "           AS trigger_price_czk, "
    "         CASE WHEN NOT back.told AND sig.reason = 'price' THEN st.prev_price_czk END AS prev_price_czk, "
    f"         CASE WHEN back.told THEN {_RETURN_REF.format(at='p.back_on_market_at')} ELSE {_ENTRY_REF} END "
    "           AS event_ref, "
    "         CASE WHEN NOT back.told THEN coalesce(sig.reason, 'other') END AS match_reason "
    "  FROM entering e "
    "  JOIN properties p ON p.id = e.property_id "
    "  LEFT JOIN LATERAL (SELECT ps.price_czk, ps.prev_price_czk FROM listing_price_steps ps "
    "                     WHERE ps.listing_id = p.repr_listing_ref_id "
    f"                      AND ps.scraped_at > greatest(p.repr_since, {_SINCE}) "
    "                     ORDER BY ps.scraped_at DESC, ps.snapshot_id DESC LIMIT 1) st ON true "
    f"  CROSS JOIN LATERAL (SELECT {_ENTRY_SIGNAL} AS reason) sig "
    f"  CROSS JOIN LATERAL (SELECT r.returned, r.returned AND %(tells_return)s AS told "
    f"                      FROM (SELECT coalesce(p.back_on_market_at > {_SINCE}, false) AS returned) r) back "
    "  WHERE NOT e.blinked "
    "    AND NOT EXISTS (SELECT 1 FROM members w JOIN properties x ON x.id = w.property_id "
    "                    WHERE x.merged_into = e.property_id "
    "                      AND (w.left_at IS NULL OR w.left_at > now() - %(blink)s::interval)) "
    # A detach writes its ledger rows closed (toolkit/property_identity): the ad left `survivor`.
    "    AND NOT EXISTS (SELECT 1 FROM listings c "
    "                    JOIN property_merge_events pe ON pe.listing_ref_id = c.id "
    "                     AND pe.undone_at > now() - %(blink)s::interval "
    "                    JOIN members w ON w.property_id = pe.survivor_property_id "
    "                     AND (w.left_at IS NULL OR w.left_at > now() - %(blink)s::interval) "
    "                    WHERE c.property_id = e.property_id) "
    # An entry is ONE alert, named by its cause: a return to the market is Back on the market, told
    # when the watchdog tells that kind, and never a New match too. A watchdog that does not tell it
    # is still told a return whose price changed, as the New match that price change is; the return
    # itself (the revived ad, the re-list's new ad or portal) is no reason of its own.
    "    AND CASE WHEN back.told THEN true "
    "             WHEN back.returned THEN coalesce(sig.reason = 'price', false) "
    "             ELSE sig.reason IS NOT NULL OR %(always_told)s END"
    "), "
    f"{_TELL_WATCHDOG}, "
    "stamped AS ("
    "  UPDATE watchdog_slices SET sliced_at = now() "
    "  WHERE subscription_id = %(subscription_id)s RETURNING 1"
    ")"
    f"{_TOLD_COUNT}"
)

# The slices no live watchdog telling 'new' keeps (switched off, retired, 'new' turned off): their
# next start takes them afresh anyway. The members go with them (ON DELETE CASCADE).
_SLICE_FORGET_SQL = (
    "DELETE FROM watchdog_slices ws WHERE NOT EXISTS ("
    "  SELECT 1 FROM notification_subscriptions s WHERE s.id = ws.subscription_id "
    "  AND s.is_active AND s.retired_at IS NULL AND 'new' = ANY(s.notify_kinds))"
)


def _slice_pass(
    conn: "psycopg.Connection", tally: _Tally, sub_id: Any, raw_spec: Any, active_since: datetime,
    kinds: list[str], entry_ref: str,
) -> None:
    """One watchdog's pass in ONE transaction under the bound, so its members and its alerts land
    together and a failing watchdog rolls back alone; the events lock, SHARED, just before the one
    statement that writes alerts, so a merge waits one statement at most (`_commit_one`'s protocol).
    A pass another worker holds is skipped; its next pass reads what that one wrote."""
    try:
        spec = WatchdogFilterSpec(**(raw_spec or {}))
        where, spec_params = _build_match_clauses(spec)
    except SPEC_REJECTIONS as exc:
        LOG.warning("matcher: subscription %s has a spec the matcher refuses: %s", sub_id, exc)
        tally.invalid += 1
        return
    params = {**spec_params, "subscription_id": str(sub_id), "active_since": active_since,
              "new_window": NEW_WINDOW, "blink": SLICE_BLINK, "always_told": _always_told(spec),
              "tells_return": "reactivated" in kinds, "entry_ref": entry_ref}
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(f"SET LOCAL statement_timeout = '{PRODUCER_STATEMENT_TIMEOUT}'")
            cur.execute(_SLICE_ENSURE_SQL, params)
            cur.execute(_SLICE_LOCK_SQL, params)
            held = cur.fetchone()
            if held is None:
                LOG.info("matcher: subscription %s is being sliced by another pass", sub_id)
                return
            started_at, sliced_at = held
            if sliced_at is None or started_at != active_since:
                cur.execute(_SLICE_RESTART_SQL, params)
                sql = _SLICE_SEED_SQL
            else:
                sql = _SLICE_PASS_SQL
                params["since"] = sliced_at - SLICE_SETTLE
            cur.execute(NOTIFICATION_EVENTS_SHARED_LOCK_SQL)
            cur.execute(sql.replace("{where}", " AND ".join(where)), params)
            row = cur.fetchone()
            tally.inserted += int(row[0]) if row else 0
    except Exception as exc:  # noqa: BLE001 — isolate one sub, keep loop alive
        LOG.exception("matcher: subscription %s failed, skipping: %s", sub_id, exc)
        tally.failed += 1


def match_once(conn: "psycopg.Connection") -> dict[str, int]:
    """Step watchdog_new: each live watchdog telling 'new' takes its slice and tells a New match for
    every property that entered it since its last pass (`_slice_pass`), after the slices no such
    watchdog keeps are dropped. The identity ('new', property, the pass's epoch) and the pass lock
    are the idempotence; a re-run after a pass finds no entry.
    """
    _commit_one(conn, _SLICE_FORGET_SQL, {})
    subs = _live_watchdogs(conn, ("new",))
    entry_ref = str(int(time.time()))
    tally = _Tally(evaluated=len(subs))
    for sub_id, raw_spec, active_since, kinds in subs:
        _slice_pass(conn, tally, sub_id, raw_spec, active_since, kinds, entry_ref)
    return tally.stats("matches_inserted")


# --- the property events: one detector per kind, for both producers (program § 3.3) --------
#
# Each detector is written once and rendered for both producers, so 'Left the market' (or any kind) means
# one thing whichever producer tells it. It reads its events `e` (the canonical ad's price steps,
# the recent delistings, the ads that brought a new portal) off the market for a watchdog's spec; a
# source with members reads its members' delistings and new portals only (`within`: the same rows,
# as every window and group there is one property's, #2504),
# and a `_Source` says who is told: `join` gives each event row `e` its `m` (source_id, account_id,
# listing_id — the canonical advert —, since and kinds), so a detector fires only for a change after `since`,
# of a kind in `kinds` (migration 735: what that watchdog or collection is set to tell), and a
# change that predates the watching never notifies. Detection never consults dismissals;
# VISIBLE_SQL hides a dismissed property's alerts at read time.


@dataclass(frozen=True)
class _Source:
    column: str  # the column naming the source, on the event and on its trigger
    ctes: str    # what `join` reads, each CTE followed by ", "
    join: str    # the event row `e` -> its `m`, one per source told about it
    within: str  # narrows the lifecycle reads to the source's members ({pid}); "" reads the market
    held: str = ""  # who of `m` is told a return `e`: only a source that held the property then


# A semi-join, never a JOIN: a property in two monitored collections is two members.
_MEMBERS_ONLY = " AND {pid} IN (SELECT property_id FROM members)"

# A return is told to a collection that held a property OFF the market. A merge returns a property
# long gone by bringing a live one in, and a collection's membership reaches the survivor by that
# merge's carry record (written in the merge's transaction, so never before the stamp it causes):
# one row moved, the rest folded onto it. A collection whose membership was MOVED there at or after
# the return did not hold the survivor; it is told only if one of those rows came from a property
# off the market as the merge saw it (`from_on_market`, kept on the append-only record, migration
# 777; NULL on an older row = unknown, not told). Undone or not: an undone carry whose row went
# back names no member, one the operator kept is still that membership.
_CARRIED_SINCE_THE_RETURN = (
    "EXISTS (SELECT 1 FROM property_merge_carries c WHERE c.to_property_id = e.property_id "
    "AND c.table_name = 'collection_properties' AND c.row_key = m.source_id "
    "AND c.created_at >= e.back_on_market_at AND {which})"
)
_HELD_AT_THE_RETURN = (
    f" AND (NOT {_CARRIED_SINCE_THE_RETURN.format(which="c.kind = 'moved'")}"
    f" OR {_CARRIED_SINCE_THE_RETURN.format(which='c.from_on_market IS FALSE')})"
)

# A collection with monitoring_enabled tells each property it holds the kinds it is set to
# (collections.notify_kinds, migration 735), from the later of when it was added
# (collection_properties.added_at) and when the collection last started telling
# (collections.monitoring_enabled_at: monitoring switched on or its kinds changed, migrations 230
# and 735). status='active' skips merged-away properties. Set-based: one statement serves every
# monitored collection.
_MONITOR = _Source(
    column="collection_id",
    ctes=(
        "members AS ("
        "  SELECT cp.collection_id AS source_id, c.account_id, p.id AS property_id, "
        "         p.repr_listing_ref_id AS listing_id, "
        "         greatest(cp.added_at, coalesce(c.monitoring_enabled_at, cp.added_at)) AS since, "
        "         c.notify_kinds AS kinds "
        "  FROM collection_properties cp "
        "  JOIN collections c ON c.id = cp.collection_id AND c.monitoring_enabled = true "
        "  JOIN properties p ON p.id = cp.property_id AND p.status = 'active' "
        # Gate on the SURROGATE, not the legacy handle: post-Gate-2 a property whose
        # repr listing is a new non-sreality row has repr_listing_id NULL but
        # repr_listing_ref_id set — gating on the legacy column would silently drop
        # exactly those properties out of collection monitoring.
        "                   AND p.repr_listing_ref_id IS NOT NULL"
        "), "
    ),
    join="JOIN members m ON m.property_id = e.property_id",
    within=_MEMBERS_ONLY,
    held=_HELD_AT_THE_RETURN,
)
# A watchdog tells each published property its spec matches NOW (`{where}`, rule 16) from when it
# last started (`active_since`), the kinds the step passes it (`%(kinds)s`: those of its own
# `notify_kinds` that the statement detects); one statement per watchdog. `l` is properties_public. The spec joins
# the event directly, so the planner tests it per event by the property's id and pushes `since` into
# the event's own index; behind a CTE of matching properties it scanned the whole cohort once per
# price step instead (a broad watchdog timed out, 2026-11-03).
_WATCHDOG = _Source(
    column="subscription_id",
    ctes="",
    join=(
        "JOIN properties_public l ON l.property_id = e.property_id AND {where} "
        f"CROSS JOIN LATERAL (SELECT %(subscription_id)s::uuid AS source_id, {_WATCHDOG_ACCOUNT} AS account_id, "
        "                           l.listing_id, "
        "                           %(active_since)s::timestamptz AS since, %(kinds)s::text[] AS kinds) m"
    ),
    within="",
)
# A watchdog telling 'new' tells its Price drop / Price rise and New portal only about a member of its
# slice as its last pass took it, of a change after the property entered (ruling Q13): the change that
# brought a property in is told once, as its New match. Only a slice taken for the watchdog's current
# start counts, so a restart's stale members tell nothing. A portal whose ad was first seen before the
# property entered (merged in later) is no New portal: the detector's own limit (§ 3.3), keyed on
# when the ad was first seen.
_WATCHDOG_SLICE = _Source(
    column="subscription_id",
    ctes=(
        "members AS ("
        f"  SELECT w.subscription_id AS source_id, {_WATCHDOG_ACCOUNT} AS account_id, w.property_id, "
        "         p.repr_listing_ref_id AS listing_id, "
        "         w.entered_at AS since, %(kinds)s::text[] AS kinds "
        "  FROM watchdog_slice_members w "
        "  JOIN watchdog_slices ws ON ws.subscription_id = w.subscription_id "
        "   AND ws.started_at = %(active_since)s::timestamptz "
        "  JOIN properties p ON p.id = w.property_id "
        "  WHERE w.subscription_id = %(subscription_id)s::uuid AND w.left_at IS NULL"
        "), "
    ),
    join="JOIN members m ON m.property_id = e.property_id",
    within=_MEMBERS_ONLY,
)

# THE canonical-ad price-step fragment (program § 3.3, step price): a step of the property's
# CANONICAL advert scraped since it became canonical (`repr_since`, migration 561) — a merge,
# detach or delisting that hands the slot over replays nothing, and the price an alert quotes is
# the price the property shows. `listing_price_steps` (migration 559) compares an advert only
# with its own previous priced snapshot, so a step never spans two.
_CANONICAL_PRICE_STEPS = (
    "canonical_steps AS ("
    "  SELECT ps.property_id, ps.listing_id, ps.snapshot_id, ps.scraped_at, "
    "         ps.price_czk, ps.prev_price_czk "
    "  FROM listing_price_steps ps "
    "  JOIN properties p ON p.id = ps.property_id "
    "   AND p.repr_listing_ref_id = ps.listing_id AND ps.scraped_at > p.repr_since "
    "  WHERE ps.scraped_at > now() - %(price_window)s::interval"
    ")"
)
_STEP_KIND = "CASE WHEN e.price_czk < e.prev_price_czk THEN 'price_drop' ELSE 'price_rise' END"


def _told(src: _Source, events: str, listing: str, kind: str, event_ref: str, where: str, *,
          prices: str = "NULL::integer AS trigger_price_czk, NULL::integer AS prev_price_czk") -> str:
    """A detector's end: who of `src` is told which of its `events` rows `e`, then `_tell`."""
    return (
        "told AS ("
        f"  SELECT m.source_id, m.account_id, e.property_id, {listing} AS listing_id, {kind} AS change_kind, "
        f"         {prices}, {event_ref} AS event_ref, NULL::text AS match_reason "
        f"  FROM {events} e {src.join} WHERE {where}"
        "), "
        f"{_tell(src.column)}{_TOLD_COUNT}"
    )


def _price_sql(src: _Source) -> str:
    """'Price drop' / 'Price rise': a canonical-ad step after `since`, of a kind the source tells.
    event_ref = the step's snapshot id, so a property that keeps dropping fires once per real cut
    and a re-scan of the window is idempotent."""
    return (
        f"WITH {src.ctes}{_CANONICAL_PRICE_STEPS}, "
        + _told(src, "canonical_steps", "e.listing_id", _STEP_KIND, "e.snapshot_id::text",
                f"e.scraped_at > m.since AND {_STEP_KIND} = ANY(m.kinds)",
                prices="e.price_czk AS trigger_price_czk, e.prev_price_czk AS prev_price_czk")
    )


def _inactive_sql(src: _Source) -> str:
    """'Left the market': the property went inactive (every listing delisted) after `since` and has STAYED
    inactive for INACTIVE_DWELL (F14). event_ref = the epoch of the latest child inactive_at (set on
    the flip, cleared on reactivation, so a re-inactivation is a fresh event), read off the recent
    delistings (`listings_inactive_at_idx`)."""
    return (
        f"WITH {src.ctes}"
        "gone AS ("
        "  SELECT g.property_id, max(g.inactive_at) AS inactive_at "
        "  FROM listings g "
        "  JOIN properties p ON p.id = g.property_id AND p.is_active = false "
        "  WHERE g.inactive_at > now() - %(monitor_window)s::interval"
        f"{src.within.format(pid='g.property_id')} "
        "  GROUP BY g.property_id "
        "  HAVING max(g.inactive_at) < now() - %(inactive_dwell)s::interval"
        "), "
        + _told(src, "gone", "m.listing_id", "'inactive'",
                "floor(extract(epoch FROM e.inactive_at))::bigint::text",
                "e.inactive_at > m.since AND 'inactive' = ANY(m.kinds)")
    )


def _reactivated_sql(src: _Source) -> str:
    """'Back on the market': the property came back after `since`, having been off the market for
    INACTIVE_DWELL or more (`properties.back_on_market_at`, stamped only then by migration 754's
    trigger: a portal blink is no return; a merge bringing a live property into one long gone is,
    told to who held the one that was gone, `_Source.held`). event_ref = the epoch of that return, so the next return is its own event. For a
    collection and for a watchdog with no slice; such a watchdog's spec is read NOW, so a property
    that returned outside it and matches it within MONITOR_WINDOW is told then."""
    return (
        f"WITH {src.ctes}"
        "back AS ("
        "  SELECT b.id AS property_id, b.back_on_market_at "
        "  FROM properties b "
        "  WHERE b.back_on_market_at > now() - %(monitor_window)s::interval "
        "    AND b.status = 'active' AND b.is_active"
        f"{src.within.format(pid='b.id')}"
        "), "
        + _told(src, "back", "m.listing_id", "'reactivated'", _RETURN_REF.format(at="e.back_on_market_at"),
                f"e.back_on_market_at > m.since AND 'reactivated' = ANY(m.kinds){src.held}")
    )


def _new_source_sql(src: _Source) -> str:
    """'New portal': a listing brought a NEW portal to the property (a cross-source sighting the
    dedup engine grouped in) after `since`; event_ref = that introducing listing's id. It is its
    portal's first ad on the property (by first seen, then the legacy handle, then the surrogate, so
    it never changes between passes) and not the property's first ad, so another portal was there
    before it. Limitation (kept, program § 3.3): fires only when that listing's first_seen_at is
    inside the window (the common "a portal just listed it" case); a merge of an OLD listing won't
    fire."""
    return (
        f"WITH {src.ctes}"
        "intro AS ("
        "  SELECT x.property_id, x.listing_id, x.first_seen_at FROM ("
        "    SELECT l.property_id, l.id AS listing_id, l.first_seen_at, "
        "           row_number() OVER (PARTITION BY l.property_id, l.source "
        "                              ORDER BY l.first_seen_at, l.sreality_id, l.id) AS rn, "
        "           min(l.first_seen_at) OVER (PARTITION BY l.property_id) AS prop_first "
        "    FROM listings l "
        "    WHERE l.property_id IN (SELECT r.property_id FROM listings r "
        "                            WHERE r.first_seen_at > now() - %(monitor_window)s::interval)"
        f"{src.within.format(pid='l.property_id')}"
        "  ) x "
        "  WHERE x.rn = 1 AND x.first_seen_at > x.prop_first "
        "    AND x.first_seen_at > now() - %(monitor_window)s::interval"
        "), "
        + _told(src, "intro", "e.listing_id", "'new_source'", "e.listing_id::text",
                "e.first_seen_at > m.since AND 'new_source' = ANY(m.kinds)")
    )


_MONITOR_PRICE_SQL = _price_sql(_MONITOR)
_WATCHDOG_PRICE_SQL = _price_sql(_WATCHDOG)
_WATCHDOG_SLICE_PRICE_SQL = _price_sql(_WATCHDOG_SLICE)
_MONITOR_INACTIVE_SQL = _inactive_sql(_MONITOR)
_WATCHDOG_INACTIVE_SQL = _inactive_sql(_WATCHDOG)
_MONITOR_REACTIVATED_SQL = _reactivated_sql(_MONITOR)
_WATCHDOG_REACTIVATED_SQL = _reactivated_sql(_WATCHDOG)
_MONITOR_NEW_SOURCE_SQL = _new_source_sql(_MONITOR)
_WATCHDOG_NEW_SOURCE_SQL = _new_source_sql(_WATCHDOG)
_WATCHDOG_SLICE_NEW_SOURCE_SQL = _new_source_sql(_WATCHDOG_SLICE)


def _watchdog_statements(kinds: list[str], step_kinds: tuple[str, ...]) -> list[str]:
    """The statements a step runs for one watchdog: those of its kinds the step detects, over its
    slice when it tells 'new' (`_WATCHDOG_SLICE`). Left the market stays on the spec (a property
    leaving the market leaves the slice with it). Back on the market is on the spec only for a
    watchdog with no slice: one telling 'new' tells a return as that property re-enters its slice
    (`_SLICE_PASS_SQL`), once and under the slice's merge and split exemptions."""
    sliced = "new" in kinds
    by_kind = {
        "price_drop": _WATCHDOG_SLICE_PRICE_SQL if sliced else _WATCHDOG_PRICE_SQL,
        "inactive": _WATCHDOG_INACTIVE_SQL,
        "new_source": _WATCHDOG_SLICE_NEW_SOURCE_SQL if sliced else _WATCHDOG_NEW_SOURCE_SQL,
    }
    by_kind["price_rise"] = by_kind["price_drop"]
    if not sliced:
        by_kind["reactivated"] = _WATCHDOG_REACTIVATED_SQL
    return list(dict.fromkeys(by_kind[k] for k in step_kinds if k in by_kind and k in kinds))


def match_changes_once(conn: "psycopg.Connection") -> dict[str, int]:
    """Step price: every canonical-ad price step of the last 7 days, from ONE detector
    (`_price_sql`), for both producers.

    - Watchdog: one `price_drop` / `price_rise` per (live watchdog telling that kind x matching
      property x step after its `active_since`). The spec matches the property's CURRENT state
      through `_build_match_clauses` (rule 16); a watchdog telling 'new' reads its slice instead,
      a step after the property entered it (`_WATCHDOG_SLICE`).
    - Collection monitor: the kinds each collection tells, per (monitored collection x member
      property x step after `monitor_since`), set-based across every monitored collection.
    """
    params: dict[str, Any] = {"price_window": PRICE_WINDOW}
    subs = _live_watchdogs(conn, PRICE_KINDS)
    tally = _Tally(evaluated=len(subs))
    for sub_id, raw_spec, active_since, kinds in subs:
        _insert_per_watchdog(
            conn, tally, sub_id, raw_spec, _watchdog_statements(kinds, PRICE_KINDS),
            {**params, "active_since": active_since, "kinds": [k for k in kinds if k in PRICE_KINDS]},
            label="change matcher",
        )
    collection_inserted = _commit_one(conn, _MONITOR_PRICE_SQL, params)
    tally.inserted += collection_inserted
    return {**tally.stats("changes_inserted"),
            "collection_changes_inserted": collection_inserted}


def match_lifecycle_once(conn: "psycopg.Connection") -> dict[str, int]:
    """Step lifecycle: 'Left the market' (`inactive`, gone for a day, F14), 'Back on the market'
    (`reactivated`, active again after a day or more away) and 'New portal'
    (`new_source`, a sibling listing appeared on another portal), one detector per kind for both
    producers; the price kinds are step price (`match_changes_once`).

    The collection monitor tells each monitored property the ones its collection is set to,
    set-based (one INSERT per kind across ALL monitored collections), so a property in N monitored
    collections fires up to N times: monitoring is per collection by design. A watchdog tells the
    ones it is set to, one INSERT per kind over the properties its spec matches now (New portal over
    its slice when it tells 'new', `_watchdog_statements`). Each dispatch carries its source and a
    per-event `event_ref`, so re-runs over an overlapping window are idempotent and a 2nd real change
    is its own event.

    There is no broker change: no property-level broker nor a broker-change timestamp keys a
    stable event (migration 656 dropped the never-emitted kind from the CHECK).
    """
    params: dict[str, Any] = {"monitor_window": MONITOR_WINDOW, "inactive_dwell": INACTIVE_DWELL}
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM collections WHERE monitoring_enabled = true")
        row = cur.fetchone()
    monitored = int(row[0]) if row else 0
    collection_inserted = sum(_commit_one(conn, sql, params) for sql in (
        _MONITOR_INACTIVE_SQL, _MONITOR_REACTIVATED_SQL, _MONITOR_NEW_SOURCE_SQL)) if monitored else 0
    subs = _live_watchdogs(conn, LIFECYCLE_KINDS)
    tally = _Tally(evaluated=len(subs))
    for sub_id, raw_spec, active_since, kinds in subs:
        _insert_per_watchdog(
            conn, tally, sub_id, raw_spec, _watchdog_statements(kinds, LIFECYCLE_KINDS),
            {**params, "active_since": active_since, "kinds": list(kinds)}, label="lifecycle matcher",
        )
    tally.inserted += collection_inserted
    return {**tally.stats("events_inserted"), "monitored_collections": monitored,
            "collection_events_inserted": collection_inserted}
