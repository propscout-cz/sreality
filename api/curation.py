"""Persistence helpers for /collections (+ /shares), /properties/{id}/notes, /artifact-links, /tags, and the one read
of a property's state as the caller sees it (the extension's lookup, an agent's own context).

CRUD over the property-grain curation tables (migration 202), keyed on `property_id` so curation
follows the property across merge/detach (toolkit.property_carriers). Every route runs on
tenant_pool.tenant_conn, so RLS scopes reads; a top-level INSERT takes one REQUIRED account_id
resolved at the route edge; a write by id is its own ownership gate (rowcount 0 -> 404, never a
SELECT probe first: a SELECT proves visibility, and a shared collection is visible, not owned).
One transaction per write, UniqueViolation -> 409, flat dicts out.

Sharing (migration 610, docs/design/collection-sharing.md) widens READS only: a shared collection
and the other party's notes marked `shared` arrive through the same projections, told apart by ONE
field, `owner_email` (null iff the row belongs to the identity the caller acts as — themselves, or
under X-Act-As the owner, migration 641). The share row itself is api/shares.py's, written only
after the tenant UPDATE gate passed.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, ContextManager

import psycopg
from fastapi import HTTPException

from api import attachments
from api import schemas as s
from api import shares
from toolkit.property_carriers import NOTIFICATION_EVENTS_SHARED_LOCK_SQL
from toolkit.property_identity import (
    merged_since,
    resolve_active_property_id,
    resolve_active_property_ids,
)


# --- collections -----------------------------------------------------------

def _is_mine(col: str) -> str:
    """The one "is this row the acting identity's" predicate every share-aware projection uses."""
    return f"{col} IN (SELECT acting_account_ids())"


_COLLECTION_IS_MINE = _is_mine("c.account_id")

# `listing_count` is kept as the field name for API/UI stability; it now counts
# member properties (the curation grain). Scalar subselects only, so the one projection serves
# SELECT, INSERT … RETURNING and UPDATE … RETURNING alike. Monitoring describes the CALLER (alerts
# go to the owner), so a shared row reads it off; labels come from share_party_emails(), which
# answers only the caller's counterparties (a recipient's own grant reads `email: null` = you).
_COLLECTION_PROJECTION = (
    "c.id, c.name, c.description, c.created_at, c.updated_at, "
    "(SELECT count(*) FROM collection_properties cp "
    " WHERE cp.collection_id = c.id) AS listing_count, "
    f"CASE WHEN {_COLLECTION_IS_MINE} THEN c.monitoring_enabled ELSE false END "
    "  AS monitoring_enabled, "
    "c.is_system, "
    f"CASE WHEN {_COLLECTION_IS_MINE} THEN NULL ELSE {shares.party_label('c.account_id')} END "
    "  AS owner_email, "
    "(SELECT coalesce(json_agg(json_build_object("
    "    'account_id', s.recipient_account_id, "
    f"    'email', {shares.party_label('s.recipient_account_id')}) ORDER BY s.created_at), "
    "  '[]'::json) "
    " FROM collection_shares s WHERE s.collection_id = c.id) AS shared_with, "
    "c.notify_kinds"
)

# `{kinds}` is %s, or DEFAULT when the body leaves notify_kinds out (migration 735's column default).
_CREATE_COLLECTION_SQL = (
    "INSERT INTO collections AS c "
    "  (name, description, monitoring_enabled, account_id, notify_kinds) "
    "VALUES (%s, %s, %s, %s, {kinds}) "
    f"RETURNING {_COLLECTION_PROJECTION}"
)

# One statement for every patch: an absent field keeps its value, and a system collection keeps
# its name in the SET so the 409 below is decided on the RETURNING row. Only the description is
# nullable, so only it tells absent from null; a null name or flag has nothing to clear (coalesce).
_UPDATE_COLLECTION_SQL = (
    "UPDATE collections c SET "
    "  name = CASE WHEN c.is_system THEN c.name ELSE coalesce(%s, c.name) END, "
    "  description = CASE WHEN %s::boolean THEN %s::text ELSE c.description END, "
    "  monitoring_enabled = coalesce(%s, c.monitoring_enabled), "
    "  notify_kinds = coalesce(%s::text[], c.notify_kinds), "
    "  updated_at = now() "
    f"WHERE c.id = %s RETURNING {_COLLECTION_PROJECTION}"
)


def create_collection(
    conn: "psycopg.Connection", body: s.CreateCollectionIn,
    account_id: str,
) -> dict[str, Any]:
    # account_id: `collections` is a top-level table with no owning parent to
    # derive it from — unlike collection_properties, whose BEFORE trigger
    # (mig 292) copies it off the parent collection — and it carries no
    # DEFAULT, so a tenant_conn INSERT that leaves it NULL fails the table's
    # WITH CHECK closed. Same shape as create_note.
    try:
        with conn.transaction(), conn.cursor() as cur:
            kinds = (body.notify_kinds,) if body.notify_kinds is not None else ()
            cur.execute(
                _CREATE_COLLECTION_SQL.replace("{kinds}", "%s" if kinds else "DEFAULT"),
                (body.name, body.description, body.monitoring_enabled, account_id, *kinds),
            )
            row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "collection name already exists")
    if row is None:
        raise RuntimeError("INSERT collections did not return a row")
    return _to_collection(row)


def list_collections(conn: "psycopg.Connection") -> dict[str, Any]:
    sql = (
        f"SELECT {_COLLECTION_PROJECTION} FROM collections c "
        "ORDER BY c.updated_at DESC"
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    data = [_to_collection(r) for r in rows]
    return {"data": data, "total": len(data)}


def get_collection(
    conn: "psycopg.Connection", collection_id: int,
) -> dict[str, Any]:
    """The collection + its member property rollups; `sreality_id` is the repr listing."""
    coll = _fetch_collection(conn, collection_id)
    if coll is None:
        raise HTTPException(404, "collection not found")

    properties_sql = (
        "SELECT cp.property_id, p.repr_listing_id, "
        # ONE place string (migration 503), the property's LOCATION ad's since
        # 636 (rule 15), the same label Browse shows for the same card; price
        # and area stay the canonical ad's. Taken off properties_public
        # rather than from a `listing_location` join because this route runs on
        # the tenant pool (`SET LOCAL ROLE authenticated`) and migration 501
        # revoked the answer table from that role; an owner-rights `_public` view
        # is how a browser-role query reaches it.
        "       pp.display_label, "
        "       p.disposition, p.subtype, "
        "       p.area_m2, p.current_price_czk, p.last_seen_at, p.is_active, cp.added_at, "
        "       rl.source "
        "FROM collection_properties cp "
        "JOIN properties p ON p.id = cp.property_id "
        # Surrogate join, not the legacy handle — same pre-Gate-2 hardening as
        # #873's Browse fix (a non-sreality repr would otherwise blank `source`).
        # The VIEW, not the table: this route runs under `SET LOCAL ROLE
        # authenticated` and `listings` carries RLS with no policy, so the bare
        # table matched nothing and `source` came back NULL for every row.
        # listings_public is the same rows through owner rights (migration 494).
        "LEFT JOIN listings_public rl ON rl.id = p.repr_listing_ref_id "
        "LEFT JOIN properties_public pp ON pp.property_id = cp.property_id "
        "WHERE cp.collection_id = %s "
        "ORDER BY cp.added_at DESC"
    )
    with conn.cursor() as cur:
        cur.execute(properties_sql, (collection_id,))
        rows = cur.fetchall()
    properties = [
        {
            "property_id":  int(r[0]),
            "sreality_id":  int(r[1]) if r[1] is not None else None,
            "display_label": r[2],
            "disposition":  r[3],
            "subtype":      r[4],
            "area_m2":      float(r[5]) if r[5] is not None else None,
            "price_czk":    r[6],
            "last_seen_at": _iso(r[7]),
            "is_active":    bool(r[8]),
            "added_at":     _iso(r[9]),
            "source":       r[10],
        }
        for r in rows
    ]
    return {"collection": coll, "properties": properties}


def update_collection(
    conn: "psycopg.Connection",
    collection_id: int,
    body: s.UpdateCollectionIn,
) -> dict[str, Any]:
    set_description = "description" in body.model_fields_set
    if body.name is None and body.monitoring_enabled is None and body.notify_kinds is None and not set_description:
        raise HTTPException(422, "nothing to update")
    try:
        # The UPDATE is the ownership gate (rowcount 0 -> 404); an HTTPException raised inside
        # the transaction rolls it back, so a refused system rename writes nothing.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(_UPDATE_COLLECTION_SQL,
                        (body.name, set_description, body.description, body.monitoring_enabled, body.notify_kinds,
                         collection_id))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(404, "collection not found")
            coll = _to_collection(row)
            if coll["is_system"] and body.name is not None and body.name != coll["name"]:
                raise HTTPException(409, "the system collection cannot be renamed")
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "collection name already exists")
    return coll


def delete_collection(
    conn: "psycopg.Connection", collection_id: int,
) -> dict[str, Any]:
    # The DELETE is the ownership gate; the 409 raised inside the transaction rolls it back.
    with conn.transaction(), conn.cursor() as cur:
        # Its cascade removes notification trigger rows a merge may be moving: behind the merge.
        cur.execute(NOTIFICATION_EVENTS_SHARED_LOCK_SQL)
        cur.execute(
            "DELETE FROM collections WHERE id = %s RETURNING is_system", (collection_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "collection not found")
        if row[0]:
            raise HTTPException(409, "the system collection cannot be deleted")
    return {"deleted": True}


def add_properties_to_collection(
    conn: "psycopg.Connection",
    collection_id: int,
    body: s.AddPropertiesToCollectionIn,
) -> dict[str, Any]:
    """Insert a batch of (collection_id, property_id) rows.

    INSERT ... ON CONFLICT DO NOTHING — already-present pairs count as
    skipped, property_ids that aren't in the properties table fail the FK
    and are reported via 422. `added_ids` names exactly the rows this call made.
    """
    if not body.property_ids:
        raise HTTPException(422, "property_ids must be non-empty")
    sql = (
        "INSERT INTO collection_properties (collection_id, property_id) "
        "SELECT %s, unnest(%s::bigint[]) "
        "ON CONFLICT (collection_id, property_id) DO NOTHING RETURNING property_id"
    )
    try:
        with conn.transaction(), conn.cursor() as cur:
            # The bump is the ownership gate, so it runs first: rowcount 0 -> 404 before any INSERT.
            cur.execute(
                "UPDATE collections SET updated_at = now() WHERE id = %s",
                (collection_id,),
            )
            if cur.rowcount == 0:
                raise HTTPException(404, "collection not found")
            # Redirect merged-away property_ids to their live survivor so
            # membership never lands on a retired property (dedup-stability).
            resolved = resolve_active_property_ids(conn, body.property_ids)
            missing = [p for p in body.property_ids if p not in resolved]
            if missing:
                raise HTTPException(
                    422, f"one or more property_ids do not exist: {missing}",
                )
            survivor_ids = list({resolved[p] for p in body.property_ids})
            cur.execute(sql, (collection_id, survivor_ids))
            added_ids = sorted(int(r[0]) for r in cur.fetchall())
    except psycopg.errors.ForeignKeyViolation as exc:
        raise HTTPException(
            422, f"one or more property_ids do not exist: {exc}",
        )
    return {"added": len(added_ids), "skipped": len(survivor_ids) - len(added_ids), "added_ids": added_ids}


def remove_property_from_collection(
    conn: "psycopg.Connection",
    collection_id: int,
    property_id: int,
) -> dict[str, Any]:
    sql = (
        "DELETE FROM collection_properties "
        "WHERE collection_id = %s AND property_id = %s"
    )
    with conn.transaction(), conn.cursor() as cur:
        # Merge re-points the membership row onto the survivor (rule #18), so a
        # stale id has to follow it or this DELETE matches nothing and reports
        # success-shaped failure. Unresolvable ids fall through unchanged: a
        # remove stays idempotent where an INSERT 4xx's.
        pid = resolve_active_property_id(conn, property_id) or property_id
        cur.execute(sql, (collection_id, pid))
        removed = cur.rowcount > 0
        if removed:
            cur.execute(
                "UPDATE collections SET updated_at = now() WHERE id = %s",
                (collection_id,),
            )
    return {"removed": removed}


# --- the inverse of a proposal's new collection (#2072) -----------------------

_NEW_COLLECTION_STATE_SQL = (
    "SELECT c.name, c.description, c.monitoring_enabled_at, c.updated_at, "
    "  EXISTS (SELECT 1 FROM collection_shares s WHERE s.collection_id = c.id), "
    "  ARRAY(SELECT cp.property_id FROM collection_properties cp "
    "        WHERE cp.collection_id = c.id AND cp.added_at = %(at)s), "
    "  (SELECT count(*) FROM collection_properties cp "
    "   WHERE cp.collection_id = c.id AND cp.added_at <> %(at)s) "
    "FROM collections c WHERE c.id = %(id)s"
)


@dataclass(frozen=True)
class NewCollectionUndo:
    """What Undo may do to the collection an Apply made: why it may not, else the members still the agent's and how many stay."""

    refusal: str | None = None
    removable: tuple[int, ...] = ()
    stays: int = 0


def new_collection_undo_plan(
    conn: "psycopg.Connection", record: Mapping[str, Any], applied_at: datetime,
) -> NewCollectionUndo:
    """A member is the agent's when it carries the Apply's stamp, whichever property a merge has since moved it to. A member a
    merge folded another into may hold the user's own, so once they have touched the membership it stays; while `updated_at`
    still reads the stamp, no member is theirs."""
    with conn.cursor() as cur:
        cur.execute(_NEW_COLLECTION_STATE_SQL, {"at": applied_at, "id": record["collection_id"]})
        row = cur.fetchone()
    if row is None:
        return NewCollectionUndo("You already deleted this collection.")
    name, description, monitored_at, updated_at, shared, ours, others = row
    ours = [int(i) for i in ours]
    if name != record["name"] or description != record["description"]:
        return NewCollectionUndo("You renamed or edited this collection, so Undo leaves it to you.")
    if monitored_at is not None:
        return NewCollectionUndo("You turned on monitoring for this collection, so Undo leaves it to you.")
    if shared:
        return NewCollectionUndo("You shared this collection, so Undo leaves it to you.")
    folded = merged_since(conn, ours, applied_at) if updated_at != applied_at else set()
    removable = tuple(i for i in ours if i not in folded)
    stays = int(others) + len(folded)
    if stays and not removable:
        return NewCollectionUndo("Nothing of the agent's is left in this collection: what it holds is yours.")
    return NewCollectionUndo(None, removable, stays)


def undo_new_collection(
    conn: "psycopg.Connection", record: Mapping[str, Any], applied_at: datetime,
) -> None:
    """Remove exactly what the Apply added: the whole collection if nothing else is in it, else only the agent's members.
    The row lock stops a member being added between the plan and the delete (an add bumps this row first)."""
    with conn.cursor() as cur:
        # Before the row lock, as the lock's protocol orders it (delete_collection re-takes it, a no-op).
        cur.execute(NOTIFICATION_EVENTS_SHARED_LOCK_SQL)
        cur.execute("SELECT 1 FROM collections WHERE id = %s FOR UPDATE", (record["collection_id"],))
    plan = new_collection_undo_plan(conn, record, applied_at)
    if plan.refusal is not None:
        raise HTTPException(409, plan.refusal)
    if not plan.stays:
        delete_collection(conn, record["collection_id"])
        return
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "DELETE FROM collection_properties "
            "WHERE collection_id = %s AND property_id = ANY(%s) AND added_at = %s",
            (record["collection_id"], list(plan.removable), applied_at),
        )
        cur.execute("UPDATE collections SET updated_at = now() WHERE id = %s", (record["collection_id"],))


# --- shares (migration 610) -------------------------------------------------


def refuse_monitoring_while_acting(act_as: uuid.UUID | None, monitoring_set: bool) -> None:
    """403 when a delegate sets the owner's collection monitoring or the events it tells: its alerts are the
    owner's (spec §3.8)."""
    if act_as is not None and monitoring_set:
        raise HTTPException(403, "collection monitoring is the owner's own setting")


# The ownership gate (shape 1): a recipient sees the row but its UPDATE matches nothing. It names
# the caller's OWN accounts, not the acting identity: sharing never delegates (migration 641).
_SHARE_GATE_SQL = (
    "UPDATE collections SET updated_at = now() "
    "WHERE id = %s AND account_id IN (SELECT current_account_ids()) RETURNING name"
)


def create_share(
    conn: "psycopg.Connection",
    open_identity_conn: Callable[[], ContextManager["psycopg.Connection"]],
    collection_id: int,
    body: s.ShareCollectionIn,
) -> dict[str, Any]:
    """Share one collection read-only with the account behind a confirmed email (owner only)."""
    shares.owner_gate(conn, _SHARE_GATE_SQL, collection_id, "collection")
    shares.grant(open_identity_conn, body.email, shares.CollectionShare(collection_id))
    coll = _fetch_collection(conn, collection_id)
    if coll is None:
        raise HTTPException(404, "collection not found")
    return coll


def delete_share(
    conn: "psycopg.Connection", collection_id: int, account_id: str,
) -> dict[str, Any]:
    """Revoke (owner) or leave (recipient): the party policy's USING decides which; 0 rows -> 404."""
    return shares.revoke_collection(conn, collection_id, account_id)


# --- notes -----------------------------------------------------------------


# owner_email: null iff the acting identity wrote it; a foreign note is readable only when marked
# shared. edited_by_email / edited_at: the note's delegated stamp (owner-only; cleared by a later edit).
# viewing_at: a viewing is a note with a date (migration 666).
_NOTE_PROJECTION = (
    "n.id, n.property_id, n.body, n.shared, n.created_at, n.updated_at, n.viewing_at, "
    f"CASE WHEN {_is_mine('n.account_id')} THEN NULL ELSE {shares.party_label('n.account_id')} END "
    "  AS owner_email, "
    f"{shares.delegated_stamp('property_notes', 'n.id::text', 'greatest(n.updated_at, n.created_at)')}"
)

# Marking shared is not an edit: updated_at moves only with the body or the viewing date.
_UPDATE_NOTE_SQL = (
    "UPDATE property_notes n SET body = coalesce(%(body)s::text, n.body), "
    "  shared = coalesce(%(shared)s::boolean, n.shared), "
    "  viewing_at = CASE WHEN %(set_viewing)s::boolean THEN %(viewing_at)s::timestamptz ELSE n.viewing_at END, "
    "  updated_at = CASE WHEN %(body)s::text IS NOT NULL OR %(set_viewing)s::boolean THEN now() "
    "    ELSE n.updated_at END "
    "WHERE n.id = %(id)s AND n.property_id = %(property_id)s "
    f"RETURNING {_NOTE_PROJECTION}"
)

_LIST_NOTES_SQL = (
    f"SELECT {_NOTE_PROJECTION} FROM property_notes n "
    "WHERE n.property_id = ANY(%s) ORDER BY n.created_at DESC, n.id DESC"
)

_CREATE_NOTE_SQL = (
    "INSERT INTO property_notes AS n "
    "  (property_id, body, shared, origin_listing_id, origin_listing_ref_id, viewing_at, account_id) "
    "VALUES (%s, %s, %s, "
    "  (SELECT sreality_id FROM listing_natural_key_public WHERE id = %s), "
    "  %s, %s, %s) "
    f"RETURNING {_NOTE_PROJECTION}"
)

# The acting identity's own viewings, in date order: the Prohlídky tab's one read. A shared note
# from another author stays on its property page; this is the caller's calendar.
_LIST_VIEWINGS_SQL = (
    f"SELECT {_NOTE_PROJECTION} FROM property_notes n "
    f"WHERE n.viewing_at IS NOT NULL AND {_is_mine('n.account_id')} "
    "ORDER BY n.viewing_at, n.id"
)

_TEXT_OR_VIEWING = "a note needs text or a viewing date"


def list_notes(
    conn: "psycopg.Connection", property_id: int,
) -> dict[str, Any]:
    """The property's notes, newest first, each with its attachments (oldest first); a
    merged-away id reads its survivor's, as writes do."""
    notes = notes_of(conn, [resolve_active_property_id(conn, property_id) or property_id])
    files = attachments.attachments_by_note(conn, [n["id"] for n in notes])
    return {"data": [{**n, "attachments": files[n["id"]]} for n in notes]}


def notes_of(conn: "psycopg.Connection", property_ids: list[int]) -> list[dict[str, Any]]:
    """The notes on these properties the caller may read, newest first, without their attachments."""
    if not property_ids:
        return []
    with conn.cursor() as cur:
        cur.execute(_LIST_NOTES_SQL, (list(property_ids),))
        return [_to_note(r) for r in cur.fetchall()]


def create_note(
    conn: "psycopg.Connection",
    property_id: int,
    body: s.CreateNoteIn,
    account_id: str,
) -> dict[str, Any]:
    # origin_listing_ref_id (the surrogate) is the only provenance a caller sends;
    # the legacy origin_listing_id column (an R2-era carrier a split's note copy
    # still writes) is derived FROM it and never leaves the API.
    #
    # account_id: property_notes has no owning-parent to derive it from (unlike
    # collection_properties/property_tags, mig 292) and no DEFAULT (unlike
    # estimation_runs) — a tenant_conn caller with account_id left NULL fails
    # the table's WITH CHECK closed, so it is REQUIRED (no default): the route
    # resolves exactly one via tenant_pool.require_acting_account_id, or 400s/403s.
    #
    # The id -> sreality_id map reads through listing_natural_key_public, NOT base
    # `listings`: on the tenant conn (SET LOCAL ROLE authenticated) `listings` is
    # RLS deny-all, so `(SELECT sreality_id FROM listings ...)` folds to NULL and
    # silently drops the note's provenance. The identity view is owner-bypass +
    # PII-free (id/sreality_id/source/source_id_native only) — Amendment A5.
    try:
        with conn.transaction(), conn.cursor() as cur:
            pid = resolve_active_property_id(conn, property_id)
            if pid is None:
                raise HTTPException(404, "property not found")
            cur.execute(_CREATE_NOTE_SQL, (
                pid, body.body, body.shared,
                body.origin_listing_ref_id, body.origin_listing_ref_id,
                body.viewing_at, account_id,
            ))
            row = cur.fetchone()
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(404, "property not found")
    assert row is not None
    return _to_note(row)


def update_note(
    conn: "psycopg.Connection",
    property_id: int,
    note_id: int,
    body: s.UpdateNoteIn,
) -> dict[str, Any]:
    """Edit, (un)mark or (re)date a note in place; the UPDATE is the ownership gate, scoped by
    (id, property_id). An empty body without a viewing date is the table's check: a 422."""
    set_viewing = "viewing_at" in body.model_fields_set
    if body.body is None and body.shared is None and not set_viewing:
        raise HTTPException(422, "nothing to update")
    # The note itself was re-pointed onto the survivor at merge, so a stale
    # property_id makes that pair unsatisfiable and a live note reads as 404.
    property_id = resolve_active_property_id(conn, property_id) or property_id
    params = {"body": body.body, "shared": body.shared, "set_viewing": set_viewing,
              "viewing_at": body.viewing_at, "id": note_id, "property_id": property_id}
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(_UPDATE_NOTE_SQL, params)
            row = cur.fetchone()
    except psycopg.errors.CheckViolation:
        raise HTTPException(422, _TEXT_OR_VIEWING)
    if row is None:
        raise HTTPException(404, "note not found")
    return _to_note(row)


def list_viewings(conn: "psycopg.Connection") -> dict[str, Any]:
    """The caller's viewings across every property, earliest first (migration 666)."""
    with conn.cursor() as cur:
        cur.execute(_LIST_VIEWINGS_SQL)
        rows = cur.fetchall()
    return {"data": [_to_note(r) for r in rows]}


def delete_note(
    conn: "psycopg.Connection", property_id: int, note_id: int,
) -> dict[str, Any]:
    sql = "DELETE FROM property_notes WHERE id = %s AND property_id = %s"
    property_id = resolve_active_property_id(conn, property_id) or property_id
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(sql, (note_id, property_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "note not found")
    return {"deleted": True}


def added_note_undo_refusal(
    conn: "psycopg.Connection", note_id: int, applied_at: datetime,
) -> str | None:
    """Why Undo may not delete the note a proposal added, in the user's words, or None. Only as the Apply wrote it: an edit, a
    share mark or a file is the user's work, and deleting the note would take the file's row with it."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT n.created_at, n.updated_at, n.shared FROM property_notes n WHERE n.id = %s", (note_id,),
        )
        row = cur.fetchone()
    if row is None:
        return "You already deleted this note."
    created_at, updated_at, shared = row
    if created_at != applied_at or updated_at is not None:
        return "You edited this note, so Undo leaves it to you."
    if shared:
        return "You marked this note shared, so Undo leaves it to you."
    if attachments.attachments_by_note(conn, [note_id])[note_id]:
        return "You attached files to this note, so Undo leaves it to you."
    return None


def undo_added_note(conn: "psycopg.Connection", note_id: int, applied_at: datetime) -> None:
    """Delete the note a proposal added, or 409 with why not; the row lock stops an edit landing between the two."""
    with conn.cursor() as cur:
        cur.execute("SELECT property_id FROM property_notes WHERE id = %s FOR UPDATE", (note_id,))
        row = cur.fetchone()
    refusal = added_note_undo_refusal(conn, note_id, applied_at)
    if refusal is not None or row is None:
        raise HTTPException(409, refusal or "You already deleted this note.")
    delete_note(conn, int(row[0]), note_id)


# --- artifact link (migration 599) -----------------------------------------

_ARTIFACT_LINK_PROJECTION = "property_id, url, created_at, updated_at"


def list_artifact_links(conn: "psycopg.Connection") -> dict[str, Any]:
    """Every artifact link of the caller's account (RLS-scoped), one row per property — the
    whole-set shape every curation fact is read in, so a board of cards costs one request."""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_ARTIFACT_LINK_PROJECTION} FROM property_artifact_links ORDER BY property_id"
        )
        rows = cur.fetchall()
    return {"data": [_to_artifact_link(r) for r in rows]}


def set_artifact_link(
    conn: "psycopg.Connection",
    property_id: int,
    body: s.SetArtifactLinkIn,
    account_id: str,
) -> dict[str, Any]:
    """Set or replace the caller's link on a property (an upsert on the one-per-account key);
    the INSERT names its owner (tenancy shape 2), the route resolves exactly one."""
    sql = (
        "INSERT INTO property_artifact_links (account_id, property_id, url) VALUES (%s, %s, %s) "
        "ON CONFLICT (account_id, property_id) "
        "DO UPDATE SET url = EXCLUDED.url, updated_at = now() "
        f"RETURNING {_ARTIFACT_LINK_PROJECTION}"
    )
    with conn.transaction(), conn.cursor() as cur:
        pid = resolve_active_property_id(conn, property_id)
        if pid is None:
            raise HTTPException(404, "property not found")
        cur.execute(sql, (account_id, pid, body.url))
        row = cur.fetchone()
    assert row is not None
    return _to_artifact_link(row)


def delete_artifact_link(conn: "psycopg.Connection", property_id: int) -> dict[str, Any]:
    """Clear the caller's link (RLS-scoped, so only their own rows); idempotent."""
    pid = resolve_active_property_id(conn, property_id) or property_id
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM property_artifact_links WHERE property_id = %s", (pid,))
        removed = cur.rowcount > 0
    return {"deleted": removed}


# --- tags ------------------------------------------------------------------

_TAG_PROJECTION = (
    "t.id, t.name, t.color, t.created_at, "
    "(SELECT count(*) FROM property_tags pt WHERE pt.tag_id = t.id) "
    "  AS listing_count"
)

_CREATE_TAG_SQL = (
    "INSERT INTO tags AS t (name, color, account_id) VALUES (%s, %s, %s) "
    f"RETURNING {_TAG_PROJECTION}"
)


def list_tags(conn: "psycopg.Connection") -> dict[str, Any]:
    sql = f"SELECT {_TAG_PROJECTION} FROM tags t ORDER BY lower(t.name)"
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return {"data": [_to_tag(r) for r in rows]}


def create_tag(
    conn: "psycopg.Connection", body: s.CreateTagIn,
    account_id: str,
) -> dict[str, Any]:
    # account_id: same top-level case as create_collection — property_tags
    # inherits it from the parent tag via trigger, `tags` itself has nothing
    # to inherit from and no DEFAULT.
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(_CREATE_TAG_SQL, (body.name, body.color, account_id))
            row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "tag name already exists")
    assert row is not None
    return _to_tag(row)


def update_tag(
    conn: "psycopg.Connection",
    tag_id: int,
    body: s.UpdateTagIn,
) -> dict[str, Any]:
    """Rename and/or recolour a tag in place. Property attachments are
    untouched — the property_tags rows join by tag_id, not name."""
    sets: list[str] = []
    params: list[Any] = []
    if body.name is not None:
        sets.append("name = %s")
        params.append(body.name)
    if body.color is not None:
        sets.append("color = %s")
        params.append(body.color)
    if not sets:
        row = _fetch_tag(conn, tag_id)
        if row is None:
            raise HTTPException(404, "tag not found")
        return row
    params.append(tag_id)
    sql = f"UPDATE tags SET {', '.join(sets)} WHERE id = %s"
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(sql, params)
            if cur.rowcount == 0:
                raise HTTPException(404, "tag not found")
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "tag name already exists")
    row = _fetch_tag(conn, tag_id)
    assert row is not None
    return row


def delete_tag(
    conn: "psycopg.Connection", tag_id: int,
) -> dict[str, Any]:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM tags WHERE id = %s", (tag_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "tag not found")
    return {"deleted": True}


def attach_tag(
    conn: "psycopg.Connection",
    property_id: int,
    body: s.AttachTagIn,
) -> dict[str, Any]:
    """Attach a tag to a property. Idempotent (ON CONFLICT DO NOTHING)."""
    sql = (
        "INSERT INTO property_tags (property_id, tag_id) VALUES (%s, %s) "
        "ON CONFLICT (property_id, tag_id) DO NOTHING"
    )
    try:
        with conn.transaction(), conn.cursor() as cur:
            pid = resolve_active_property_id(conn, property_id)
            if pid is None:
                raise HTTPException(404, "property not found")
            cur.execute(sql, (pid, body.tag_id))
            attached = cur.rowcount > 0
    except psycopg.errors.ForeignKeyViolation as exc:
        msg = str(exc).lower()
        target = "tag" if "tag_id" in msg else "property"
        raise HTTPException(404, f"{target} not found")
    return {"attached": attached}


def detach_tag(
    conn: "psycopg.Connection",
    property_id: int,
    tag_id: int,
) -> dict[str, Any]:
    sql = (
        "DELETE FROM property_tags WHERE property_id = %s AND tag_id = %s"
    )
    with conn.transaction(), conn.cursor() as cur:
        pid = resolve_active_property_id(conn, property_id) or property_id
        cur.execute(sql, (pid, tag_id))
        detached = cur.rowcount > 0
    return {"detached": detached}


# --- a property's state, as the caller reads it -----------------------------

# One row per property asked, read by the extension's lookup and an agent's own context alike. RLS alone scopes it
# (acting_account_ids(), migration 641): no account is bound, so it cannot bind a wrong one (the 2026-07-23
# regression was a second definition, an explicit account silently binding NULL).
STATE_COLS = (
    "property_id", "stage_id", "stage_key", "stage_label", "stage_code", "stage_color", "entered_stage_at",
    "collection_ids", "tag_ids", "dismissed",
)
_PROPERTY_STATE_SQL = """
SELECT
    t.property_id,
    pc.stage_id, pc.key, pc.label, pc.code, pc.color, pc.entered_stage_at,
    (SELECT coalesce(array_agg(cp.collection_id ORDER BY cp.collection_id), array[]::bigint[])
       FROM collection_properties cp
      WHERE cp.property_id = t.property_id) AS collection_ids,
    (SELECT coalesce(array_agg(pt.tag_id ORDER BY pt.tag_id), array[]::bigint[])
       FROM property_tags pt
      WHERE pt.property_id = t.property_id) AS tag_ids,
    EXISTS (SELECT 1 FROM property_dismissals_public pd
             WHERE pd.property_id = t.property_id) AS dismissed
FROM unnest(%s::bigint[]) AS t(property_id)
-- A LATERAL, not a plain join: RLS is PLURAL (every account the caller belongs to), so a
-- multi-membership caller could match more than one card and multiply the rows. Such a
-- caller sees the most recently updated card; the active-account primitive is the future fix.
LEFT JOIN LATERAL (
    SELECT pp.stage_id, ps.key, ps.label, ps.code, ps.color, pp.entered_stage_at
    FROM property_pipeline pp
    JOIN pipeline_stages ps ON ps.id = pp.stage_id
    WHERE pp.property_id = t.property_id
    ORDER BY pp.updated_at DESC, pp.account_id
    LIMIT 1
) pc ON true
"""


def property_state(conn: "psycopg.Connection", property_ids: list[int]) -> list[dict[str, Any]]:
    """Each property's pipeline card (stage_* null without one), the collections and tags holding it, and whether
    the caller dismissed it."""
    if not property_ids:
        return []
    with conn.cursor() as cur:
        cur.execute(_PROPERTY_STATE_SQL, (list(property_ids),))
        return [dict(zip(STATE_COLS, row, strict=True)) for row in cur.fetchall()]


# --- helpers ---------------------------------------------------------------


def _fetch_collection(
    conn: "psycopg.Connection", collection_id: int,
) -> dict[str, Any] | None:
    sql = (
        f"SELECT {_COLLECTION_PROJECTION} FROM collections c "
        "WHERE c.id = %s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (collection_id,))
        row = cur.fetchone()
    if row is None:
        return None
    return _to_collection(row)


def _fetch_tag(
    conn: "psycopg.Connection", tag_id: int,
) -> dict[str, Any] | None:
    sql = f"SELECT {_TAG_PROJECTION} FROM tags t WHERE t.id = %s"
    with conn.cursor() as cur:
        cur.execute(sql, (tag_id,))
        row = cur.fetchone()
    if row is None:
        return None
    return _to_tag(row)


def _to_collection(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id":                 int(row[0]),
        "name":               row[1],
        "description":        row[2],
        "created_at":         _iso(row[3]),
        "updated_at":         _iso(row[4]),
        "listing_count":      int(row[5]),
        "monitoring_enabled": bool(row[6]),
        "is_system":          bool(row[7]),
        "owner_email":        row[8],
        "shared_with":        list(row[9]),
        "notify_kinds":       list(row[10]),
    }


def _to_note(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id":          int(row[0]),
        "property_id": int(row[1]),
        "body":        row[2],
        "shared":      bool(row[3]),
        "created_at":  _iso(row[4]),
        "updated_at":  _iso(row[5]),
        "viewing_at":  _iso(row[6]),
        "owner_email": row[7],
        "edited_by_email": row[8],
        "edited_at":   _iso(row[9]),
    }


def _to_artifact_link(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "property_id": int(row[0]),
        "url":         row[1],
        "created_at":  _iso(row[2]),
        "updated_at":  _iso(row[3]),
    }


def _to_tag(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id":            int(row[0]),
        "name":          row[1],
        "color":         row[2],
        "created_at":    _iso(row[3]),
        "listing_count": int(row[4]),
    }


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    return v
