"""FastAPI routes for broker intelligence reads.

Mounted under `/brokers/*` on real Supabase-Auth identity (`verify_jwt`), never
`require_token`: that gate discards the claims `apply_pii_policy` needs for the admin
unmask — and until 2026-10-13 it also admitted a static key inlined into the SPA
bundle, so anyone holding the public bundle could pull 2000 brokers' unmasked email +
phone off the old leaderboard (D1/D2 of the 2026-08-12 broker E2E review). Any logged-in user now reads the broker graph with
contact PII replaced by has_email / has_phone flags — `apply_pii_policy`, applied
to every envelope so a widened view can't leak through an un-guarded route — and
only an admin gets the values. The one exception is `POST /brokers/by-listings`, the
property page's and board card's broker list: every signed-in caller gets the values
there (operator ruling 2026-10-18). The dedicated contacts endpoint is `require_admin`.

Thin HTTP layer over `toolkit.brokers` and the broker board (`api.broker_board`); every response is the standard
envelope.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api import dependencies as deps
from api import tenant_pool
from api.broker_board import BoardArgs, board
from api.cursor import decode_cursor, encode_cursor
from api.location_filter import chips_from_params
from toolkit import brokers
from toolkit.filter_registry import PORTAL_OPTIONS

router = APIRouter(prefix="/brokers", tags=["brokers"])
_PORTALS = frozenset(o.value for o in PORTAL_OPTIONS)


class ListingIdsIn(BaseModel):
    listing_ids: list[int] = Field(default_factory=list, max_length=brokers.MAX_BATCH)


def _policy(envelope: dict[str, Any], claims: dict[str, Any]) -> dict[str, Any]:
    return brokers.apply_pii_policy(envelope, include_pii=deps.is_admin(claims))


@router.post("/board")
def post_board(
    body: BoardArgs,
    conn: Any = Depends(deps.get_db_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    """Browse's Makléři tab: the cohort's brokers by volume and speed (operator ruling 2026-10-29: every signed-in
    user); contacts as every other /brokers read shows them."""
    return _policy(board(conn, body, contacts=True), claims)


@router.get("/firm-options")
def get_firm_options(
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    conn: Any = Depends(tenant_pool.read_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    return _policy(brokers.firm_options(conn, q=q, limit=limit), claims)


@router.get("/search")
def get_search(
    q: str = Query(min_length=1),
    limit: int = Query(default=12, ge=1, le=100),
    conn: Any = Depends(tenant_pool.read_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    # The only read whose PREDICATE is caller-supplied, so the policy has to reach
    # the query itself: masking the projection alone left the ILIKE matching text
    # the response redacted, i.e. a guess-confirming oracle over it.
    admin = deps.is_admin(claims)
    return _policy(brokers.search(conn, q, limit=limit, include_pii=admin), claims)


@router.post("/by-listings")
def post_listing_brokers(
    body: ListingIdsIn,
    conn: Any = Depends(deps.get_db_conn),
    _: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    return brokers.apply_pii_policy(brokers.listing_brokers(conn, body.listing_ids),
                                    include_pii=True)


@router.get("/{broker_id}")
def get_broker(
    broker_id: int,
    conn: Any = Depends(tenant_pool.read_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    result = brokers.get_broker(conn, broker_id)
    if result is None:
        raise HTTPException(status_code=404, detail="broker not found")
    return _policy(result, claims)


@router.get("/{broker_id}/properties")
def get_broker_properties(
    broker_id: int,
    category_main: str | None = Query(default=None),
    category_type: str | None = Query(default=None),
    districts_lvl: str | None = Query(default=None, description="Browse's place chips: their levels, CSV"),
    districts_id: str | None = Query(default=None, description="Their RÚIAN codes, CSV, aligned with the levels"),
    districts_excl: str | None = Query(default=None, description="1 = exclude, 0 = include, CSV, aligned"),
    cursor: str | None = Query(default=None, description="Keyset cursor (next_cursor)"),
    conn: Any = Depends(tenant_pool.read_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    """The broker's inventory, one row per property (their book), a page at a time, optionally narrowed to a type, a
    deal and Browse's place chips; the first page counts the whole selection (`metadata.total`)."""
    try:
        districts = chips_from_params(districts_lvl, districts_id, districts_excl)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"malformed place chips: {exc}") from exc
    after = None
    if cursor is not None:
        try:
            (active, at), property_id = decode_cursor(cursor)
            if not isinstance(active, bool) or not isinstance(property_id, int):
                raise ValueError("malformed cursor")
            after = (active, datetime.fromisoformat(at).isoformat(), property_id)
        except (ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail="malformed cursor") from exc
    result = brokers.broker_properties(conn, broker_id, category_main=category_main,
                                       category_type=category_type, districts=districts, after=after)
    nxt = result["metadata"].pop("next_after", None)
    result["next_cursor"] = encode_cursor([nxt[:2], nxt[2]]) if nxt else None
    return _policy(result, claims)


@router.get("/{broker_id}/property-ids")
def get_broker_property_ids(
    broker_id: int,
    status: Literal["any", "active", "inactive"] = "any",
    portal: list[str] = Query(default=[]),
    conn: Any = Depends(deps.get_db_conn),
    claims: dict = Depends(deps.verify_jwt),
) -> dict[str, Any]:
    # A bare id list carries no PII, so _policy is a no-op on `data` here -- but
    # every non-admin /brokers route runs through it uniformly (see
    # test_the_pii_gate_covers_every_non_admin_broker_route), so this one does too
    # rather than being a hand-picked exception someone has to remember to update.
    unknown = sorted(set(portal) - _PORTALS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown portal(s): {', '.join(unknown)}")
    return _policy(brokers.broker_property_ids(conn, broker_id, status=status, portals=portal),
                   claims)


@router.get("/{broker_id}/contacts")
def get_broker_contacts(
    broker_id: int,
    conn: Any = Depends(deps.get_db_conn),
    _: dict = Depends(deps.require_admin),
) -> dict[str, Any]:
    return brokers.broker_contacts(conn, broker_id)
