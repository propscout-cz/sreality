"""FastAPI routes for the Watchdog (new-listing notification) surface.

Mounted under `/notifications/*`.

The user-facing surface — subscription CRUD, the dispatch feed, unread-count,
mark-seen/mark-all-seen — runs on the **tenant pool** (`tenant_pool.tenant_conn`,
RLS-scoped by the caller's JWT claims), so every read/write is account-isolated
by the policies migrations 290/292 put on `notification_subscriptions` /
`notification_dispatches`. There is no bypass: `verify_jwt` accepts a real Supabase
JWT and nothing else, and `tenant_conn` has no fallback connection — RLS is a live
boundary on every request. Reads here take no account at all (`current_account_ids()`
is the scope); `POST /subscriptions` is the one write, and it carries exactly one
account via `tenant_pool.require_account_id`. Doctrine:
`.claude/skills/database/references/tenancy.md`.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api import notifications as nf
from api import tenant_pool
from api.notifications import WatchdogFilterSpec

router = APIRouter(prefix="/notifications", tags=["notifications"])


# --- request bodies -------------------------------------------------------


class CreateSubscriptionIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    filter_spec: WatchdogFilterSpec
    is_active: bool = True
    notify_kinds: nf.NotifyKinds | None = None


class UpdateSubscriptionIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    filter_spec: WatchdogFilterSpec | None = None
    is_active: bool | None = None
    notify_kinds: nf.NotifyKinds | None = None


# --- subscriptions --------------------------------------------------------


@router.get("/subscriptions")
def get_subscriptions(
    conn: tenant_pool.TenantConn,
    include_inactive: bool = True,
) -> dict[str, Any]:
    rows = nf.list_subscriptions(conn, include_inactive=include_inactive)
    return {"data": rows, "total": len(rows)}


@router.post("/subscriptions")
def post_subscription(
    body: CreateSubscriptionIn,
    conn: tenant_pool.TenantConn,
    account_id: uuid.UUID = Depends(tenant_pool.require_account_id),
) -> dict[str, Any]:
    return nf.create_subscription(
        conn,
        name=body.name,
        filter_spec=body.filter_spec,
        is_active=body.is_active,
        notify_kinds=body.notify_kinds,
        account_id=account_id,
    )


@router.get("/subscriptions/{subscription_id}")
def get_subscription(
    subscription_id: str,
    conn: tenant_pool.TenantConn,
) -> dict[str, Any]:
    row = nf.get_subscription(conn, subscription_id)
    if row is None:
        raise HTTPException(status_code=404, detail="subscription not found")
    return row


@router.put("/subscriptions/{subscription_id}")
def put_subscription(
    subscription_id: str,
    body: UpdateSubscriptionIn,
    conn: tenant_pool.TenantConn,
) -> dict[str, Any]:
    row = nf.update_subscription(
        conn,
        subscription_id,
        name=body.name,
        filter_spec=body.filter_spec,
        is_active=body.is_active,
        notify_kinds=body.notify_kinds,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="subscription not found")
    return row


@router.delete("/subscriptions/{subscription_id}")
def delete_subscription(
    subscription_id: str,
    conn: tenant_pool.TenantConn,
) -> dict[str, Any]:
    """Retire the watchdog (F21): it stops matching and leaves the list, its alerts stay as hidden history."""
    if not nf.delete_subscription(conn, subscription_id):
        raise HTTPException(status_code=404, detail="subscription not found")
    return {"deleted": True}


# --- dispatches (the feed) ------------------------------------------------


def _feed_filter(
    source_kind: Annotated[list[nf.SourceKind], Query()] = [],
    subscription_id: Annotated[list[uuid.UUID], Query()] = [],
    collection_id: Annotated[list[Annotated[int, Field(ge=1, le=2**63 - 1)]], Query()] = [],
    change_kind: Annotated[list[nf.WatchdogKind], Query()] = [],
    seen: Literal["all", "unseen"] = "all",
) -> nf.FeedFilter:
    """The feed's filter off the query string, each list a repeated key; the one reader for both routes below."""
    return nf.FeedFilter(
        tuple(source_kind), tuple(subscription_id), tuple(collection_id), tuple(change_kind), seen)


FeedFilterQuery = Annotated[nf.FeedFilter, Depends(_feed_filter)]


@router.get("/dispatches")
def get_dispatches(
    conn: tenant_pool.TenantConn,
    feed: FeedFilterQuery,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, description="Keyset cursor (next_cursor)"),
) -> dict[str, Any]:
    try:
        return nf.list_dispatches(conn, feed, limit=limit, cursor=cursor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/unread-count")
def get_unread_count(
    conn: tenant_pool.TenantConn,
) -> dict[str, int]:
    """`{"unread_count": N}`, the one unread number; RLS scopes it to the caller's own account."""
    return nf.get_unread_count(conn)


@router.post("/mark-all-seen")
def post_mark_all_seen(
    conn: tenant_pool.TenantConn,
    feed: FeedFilterQuery,
) -> dict[str, int]:
    """Mark seen every unseen dispatch the feed shows under the same filter; the tenant pool's RLS
    UPDATE policy scopes the account-blind UPDATE to the caller's own dispatches."""
    return {"updated": nf.mark_all_seen(conn, feed)}


@router.post("/dispatches/{dispatch_id}/mark-seen")
def post_mark_seen(
    dispatch_id: str,
    conn: tenant_pool.TenantConn,
) -> dict[str, Any]:
    row = nf.mark_dispatch_seen(conn, dispatch_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dispatch not found")
    return row

