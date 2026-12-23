"""Persistence for the deal pipeline (migration 205): an account's stages and
its cards, at most one card per property per account; a bookmark is a card at
the entry stage.

Every WRITE path takes exactly one required account_id (resolved at the route
edge by tenant_pool.require_acting_account_id: the caller's own account, or under
X-Act-As the owner whose edit share migration 641 grants) and predicates with `account_id = %s`.
Explicit even under RLS, and NOT because RLS can be bypassed: the PK is
(account_id, property_id) and `pipeline_stages_one_entry` is unique per account,
so a write must NAME its one owner — RLS's WITH CHECK can validate the account a
row claims, it cannot choose one.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime
from typing import Any

import psycopg
from fastapi import HTTPException

from api import schemas as s
from api import shares
from api.dismissals import lift_dismissals_of_live_deals
from toolkit.property_identity import merged_since, resolve_active_property_id


def list_stages(conn: "psycopg.Connection") -> dict[str, Any]:
    """The caller's stages — RLS-only: no account argument, because reading is
    "what may I see" (`acting_account_ids()`), not "which account am I writing"."""
    sql = (
        f"SELECT {_STAGE_COLUMNS} "
        "FROM pipeline_stages WHERE archived_at IS NULL ORDER BY position"
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return {"data": [_to_stage(r) for r in rows]}


def create_stage(
    conn: "psycopg.Connection", body: s.CreateStageIn, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Append a new column to the right. New stages are never the entry stage."""
    _validate_color(body.color)
    _validate_code(body.code)
    with conn.transaction(), conn.cursor() as cur:
        key = _unique_key(cur, body.label, account_id)
        cur.execute(
            "SELECT coalesce(max(position), 0) + 1 FROM pipeline_stages "
            "WHERE account_id = %s",
            (account_id,),
        )
        position = int(cur.fetchone()[0])
        cur.execute(
            "INSERT INTO pipeline_stages "
            "  (key, label, position, color, is_terminal, account_id, code) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            f"RETURNING {_STAGE_COLUMNS}",
            (
                key, body.label, position, body.color, body.is_terminal,
                account_id, body.code,
            ),
        )
        row = cur.fetchone()
    return _to_stage(row)


def update_stage(
    conn: "psycopg.Connection", stage_id: int, body: s.UpdateStageIn, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Rename / recolor / recode / retag a stage, or move the entry crown or a role onto it."""
    _validate_color(body.color)
    _validate_code(body.code)
    if body.is_entry is False:
        raise HTTPException(
            422, "re-home the entry stage by crowning another, not by un-crowning",
        )
    with conn.transaction(), conn.cursor() as cur:
        # account-scoped (like every write in this module): a bare
        # `WHERE id = %s` would 404-or-rename by id alone, so a stage id leaked
        # from another account would decide the row instead of RLS.
        cur.execute(
            "SELECT is_entry, is_terminal, role, archived_at IS NOT NULL FROM pipeline_stages "
            "WHERE id = %s AND account_id = %s",
            (stage_id, account_id),
        )
        cur_row = cur.fetchone()
        if cur_row is None:
            raise HTTPException(404, "stage not found")
        cur_entry, cur_terminal, cur_role = bool(cur_row[0]), bool(cur_row[1]), cur_row[2]
        archived = bool(cur_row[3])

        final_entry = body.is_entry if body.is_entry is not None else cur_entry
        final_terminal = (
            body.is_terminal if body.is_terminal is not None else cur_terminal
        )
        set_role = "role" in body.model_fields_set
        final_role = body.role if set_role else cur_role
        if final_entry and final_terminal:
            raise HTTPException(422, "the entry stage cannot also be terminal")
        if final_role == "viewing" and final_terminal:
            # Migration 734's pipeline_stages_viewing_open, said in words.
            raise HTTPException(422, "the viewing stage cannot be terminal")
        if set_role and body.role is not None and archived:
            # pipeline_stages_archived_no_role, said in words.
            raise HTTPException(422, "an archived stage takes no role")

        if set_role and body.role is not None and body.role != cur_role:
            # One stage per role per account (pipeline_stages_one_role): the role
            # leaves its old stage in the same transaction.
            cur.execute(
                "UPDATE pipeline_stages SET role = NULL, updated_at = now() "
                "WHERE role = %s AND id <> %s AND account_id = %s",
                (body.role, stage_id, account_id),
            )

        if body.is_entry:  # move the single-entry crown onto this stage
            # account-scoped: `pipeline_stages_one_entry` is unique PER
            # account (mig 294), so the un-crown must name this account's crown.
            cur.execute(
                "UPDATE pipeline_stages SET is_entry = false, updated_at = now() "
                "WHERE is_entry AND id <> %s "
                "AND account_id = %s",
                (stage_id, account_id),
            )

        sets: list[str] = []
        params: list[Any] = []
        if body.label is not None:
            sets += ["label = %s"]
            params += [body.label]
        if "color" in body.model_fields_set:
            sets += ["color = %s"]
            params += [body.color]
        # model_fields_set (not `is not None`): an explicit null clears the badge
        # back to the ordinal fallback, which `is not None` would swallow.
        if "code" in body.model_fields_set:
            sets += ["code = %s"]
            params += [body.code]
        if body.is_terminal is not None:
            sets += ["is_terminal = %s"]
            params += [body.is_terminal]
        if body.is_entry is not None:
            sets += ["is_entry = %s"]
            params += [body.is_entry]
        if set_role:
            sets += ["role = %s"]
            params += [body.role]
        if sets:
            sets += ["updated_at = now()"]
            params += [stage_id, account_id]
            try:
                cur.execute(
                    f"UPDATE pipeline_stages SET {', '.join(sets)} "
                    "WHERE id = %s AND account_id = %s "
                    f"RETURNING {_STAGE_COLUMNS}",
                    params,
                )
            except psycopg.errors.UniqueViolation:
                # Another request crowned the entry or marked a role on this board
                # between our un-crown and this write (one per account).
                raise HTTPException(409, "the board changed at the same time; reload and try again")
            row = cur.fetchone()
            if cur_terminal and not final_terminal:
                # A closed stage re-opened: every card on it is a live deal again.
                cur.execute(
                    "SELECT property_id FROM property_pipeline "
                    "WHERE stage_id = %s AND account_id = %s",
                    (stage_id, account_id),
                )
                reopened = [int(r[0]) for r in cur.fetchall()]
                if reopened:
                    lift_dismissals_of_live_deals(cur, reopened)
        else:
            cur.execute(
                f"SELECT {_STAGE_COLUMNS} "
                "FROM pipeline_stages WHERE id = %s AND account_id = %s",
                (stage_id, account_id),
            )
            row = cur.fetchone()
    return _to_stage(row)


def reorder_stages(
    conn: "psycopg.Connection", body: s.ReorderStagesIn, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Rewrite left-to-right order. `ordered_ids` must be exactly the live set."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM pipeline_stages WHERE archived_at IS NULL "
            "AND account_id = %s",
            (account_id,),
        )
        live = {int(r[0]) for r in cur.fetchall()}
        if set(body.ordered_ids) != live or len(body.ordered_ids) != len(live):
            raise HTTPException(
                422, "ordered_ids must list every active stage exactly once",
            )
        for pos, sid in enumerate(body.ordered_ids, start=1):
            cur.execute(
                "UPDATE pipeline_stages SET position = %s, updated_at = now() "
                "WHERE id = %s",
                (pos, sid),
            )
    return list_stages(conn)


def archive_stage(
    conn: "psycopg.Connection", stage_id: int, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Soft-retire a stage. Refused if it is the entry stage or still holds cards; a
    retired stage keeps no role (migration 734), so another can take it."""
    with conn.transaction(), conn.cursor() as cur:
        # account-scoped throughout: on a bare `WHERE id = %s` the cards-check
        # would leak (via 409-vs-success) whether a foreign stage holds cards
        # even where RLS blocks the archive itself.
        # FOR UPDATE: an add at this stage (add_card locks it too) either lands
        # before this check, so the stage holds a card and stays, or waits and
        # finds it retired.
        cur.execute(
            "SELECT is_entry, archived_at FROM pipeline_stages "
            "WHERE id = %s AND account_id = %s FOR UPDATE",
            (stage_id, account_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "stage not found")
        if bool(row[0]):
            raise HTTPException(409, "crown another stage as entry before archiving this one")
        if row[1] is not None:
            return {"archived": False, "stage_id": stage_id}
        cur.execute(
            "SELECT 1 FROM property_pipeline WHERE stage_id = %s "
            "AND account_id = %s LIMIT 1",
            (stage_id, account_id),
        )
        if cur.fetchone() is not None:
            raise HTTPException(409, "stage still holds cards; move them first")
        cur.execute(
            "UPDATE pipeline_stages SET archived_at = now(), role = NULL, updated_at = now() "
            "WHERE id = %s AND account_id = %s",
            (stage_id, account_id),
        )
    return {"archived": True, "stage_id": stage_id}


def add_card(
    conn: "psycopg.Connection", body: s.AddPipelineCardIn, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Bookmark a property: insert a card at the entry stage, or at the live, open
    stage the body names (the viewing prompt's "add it there"). Idempotent: a
    property already on the board keeps its card where it is.

    Lifts the caller's dismissal when the card is live — a new card always is
    (the entry stage can't be terminal, migration 357); an existing card closed
    into a terminal stage keeps its dismissal.

    A stale property_id (cached by the extension, or from the 5-min browse_list)
    may have been merged away since; resolve it to the live survivor so the card
    never orphans onto a retired property.
    """
    try:
        with conn.transaction(), conn.cursor() as cur:
            pid = resolve_active_property_id(conn, body.property_id)
            if pid is None:
                raise HTTPException(422, "property not found")
            # The stage row is locked before max(board_position) is read, so two
            # members of the same account adding into the same stage concurrently
            # can't both read the same max() and land on the same board_position:
            # the row lock serializes them within each request's one tenant-pool
            # transaction (Amendment A1), no advisory lock needed (those are unsound
            # over the transaction pooler; mig-279 lesson).
            if body.stage_id is None:
                cur.execute(
                    "SELECT id FROM pipeline_stages "
                    "WHERE is_entry AND account_id = %s LIMIT 1",
                    (account_id,),
                )
                row = cur.fetchone()
                if row is None:
                    raise HTTPException(500, "no entry stage configured")
                target_stage_id = int(row[0])
                cur.execute("SELECT 1 FROM pipeline_stages WHERE id = %s FOR UPDATE", (target_stage_id,))
            else:
                # A closed stage is never where a card starts (a live deal born
                # closed), and a retired one is not on the board. Checked in the
                # locking read itself: a stage archived or closed meanwhile is
                # re-checked at its newest version and refused here.
                cur.execute(
                    "SELECT id FROM pipeline_stages "
                    "WHERE id = %s AND account_id = %s AND archived_at IS NULL AND NOT is_terminal "
                    "FOR UPDATE",
                    (body.stage_id, account_id),
                )
                row = cur.fetchone()
                if row is None:
                    raise HTTPException(422, "stage not found or not an open stage")
                target_stage_id = int(row[0])
            # board_position is per (account, stage): scope the max by account so
            # the query is served by mig-357's (account_id, stage_id,
            # board_position) index.
            cur.execute(
                "SELECT coalesce(max(board_position), 0) + 1 "
                "FROM property_pipeline "
                "WHERE account_id = %s AND stage_id = %s",
                (account_id, target_stage_id),
            )
            next_pos = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO property_pipeline "
                "  (property_id, stage_id, board_position, account_id) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING "
                "RETURNING property_id",
                (pid, target_stage_id, next_pos, account_id),
            )
            added = cur.fetchone() is not None
            if added:
                cur.execute(
                    "INSERT INTO property_pipeline_events "
                    "  (property_id, to_stage_id, reason, account_id) "
                    "VALUES (%s, %s, 'operator', %s)",
                    (pid, target_stage_id, account_id),
                )
            lift_dismissals_of_live_deals(cur, [pid])
    except psycopg.errors.ForeignKeyViolation:
        # Reachable only from the property_pipeline INSERT's property/account FK
        # (a stale/merged-away property, or an unknown account) — genuinely
        # "property not found". The events INSERT that follows reuses the same
        # pid/stage/account the card INSERT already validated, so it can never be
        # the first FK violation and be misattributed here.
        raise HTTPException(422, "property not found")
    card = _fetch_card(conn, pid, account_id)
    if card is None:
        raise RuntimeError("pipeline card vanished after insert")
    return {**card, "added": added}


def remove_card(
    conn: "psycopg.Connection", property_id: int, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Un-bookmark: drop the card, logging its prior stage to the ledger.

    Resolves the same stale property_id `add_card` does — the two halves of one
    <PipelineMark> toggle (rule #22) must agree on which property they mean, and
    the ledger event below would otherwise be stamped with a retired id.
    """
    with conn.transaction(), conn.cursor() as cur:
        property_id = resolve_active_property_id(conn, property_id) or property_id
        cur.execute(
            "SELECT stage_id FROM property_pipeline "
            "WHERE property_id = %s AND account_id = %s",
            (property_id, account_id),
        )
        row = cur.fetchone()
        if row is None:
            return {"removed": False}
        from_stage_id = int(row[0])
        cur.execute(
            "DELETE FROM property_pipeline "
            "WHERE property_id = %s AND account_id = %s",
            (property_id, account_id),
        )
        cur.execute(
            "INSERT INTO property_pipeline_events "
            "  (property_id, from_stage_id, reason, account_id) "
            "VALUES (%s, %s, 'operator', %s)",
            (property_id, from_stage_id, account_id),
        )
        # A tip is reached only through its card, so it goes with the card (the property stays, rule 3).
        cur.execute(
            "DELETE FROM property_tips WHERE property_id = %s AND account_id = %s",
            (property_id, account_id),
        )
    return {"removed": True}


def added_card_undo_refusal(
    conn: "psycopg.Connection", property_id: int, applied_at: datetime, *,
    account_id: uuid.UUID,
) -> str | None:
    """Why Undo may not take back the card a proposal added at the entry stage, in the user's words, or None. Rule 22 keeps
    every other removal a deliberate one: Undo is only for THAT card, untouched, still at the entry stage. A merge may have
    folded the user's own card into it (`toolkit.pipeline_identity`), so a merged property's card is never taken."""
    if merged_since(conn, [property_id], applied_at):
        return "This property has been merged with another since, so Undo can't tell the agent's card from yours."
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pp.added_at, pp.entered_stage_at, pp.updated_at, ps.is_entry "
            "FROM property_pipeline pp JOIN pipeline_stages ps ON ps.id = pp.stage_id "
            "WHERE pp.property_id = %s AND pp.account_id = %s",
            (property_id, account_id),
        )
        row = cur.fetchone()
    if row is None:
        return "You already took this card off your board."
    added_at, entered_stage_at, updated_at, is_entry = row
    if added_at != applied_at:
        return "This card is not the one the agent added, so Undo leaves it to you."
    if not is_entry or entered_stage_at != applied_at or updated_at != applied_at:
        return "You moved this card, so it is your deal now; close it into a final stage if you don't want it."
    return None


def undo_added_card(
    conn: "psycopg.Connection", property_id: int, applied_at: datetime, *,
    account_id: uuid.UUID,
) -> None:
    """Take back the card a proposal added, or 409 with why not; the row lock stops a move landing between the two."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM property_pipeline WHERE property_id = %s AND account_id = %s FOR UPDATE",
            (property_id, account_id),
        )
    refusal = added_card_undo_refusal(conn, property_id, applied_at, account_id=account_id)
    if refusal is not None:
        raise HTTPException(409, refusal)
    remove_card(conn, property_id, account_id=account_id)


def move_card(
    conn: "psycopg.Connection", property_id: int, body: s.MoveCardIn, *,
    account_id: uuid.UUID,
) -> dict[str, Any]:
    """Move a card to another stage and/or reorder it within a stage.

    A stage change stamps `entered_stage_at` and logs a `moved` event; a pure
    within-stage reorder (only `board_position`) is not deal history, so it logs
    nothing.
    """
    with conn.transaction(), conn.cursor() as cur:
        property_id = resolve_active_property_id(conn, property_id) or property_id
        cur.execute(
            "SELECT stage_id FROM property_pipeline WHERE property_id = %s "
            "AND account_id = %s FOR UPDATE",
            (property_id, account_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "pipeline card not found")
        from_stage_id = int(row[0])
        stage_changed = body.stage_id is not None and body.stage_id != from_stage_id

        sets: list[str] = []
        params: list[Any] = []
        if body.stage_id is not None:
            sets.append("stage_id = %s")
            params.append(body.stage_id)
            if stage_changed:
                sets.append("entered_stage_at = now()")
        if body.board_position is not None:
            sets.append("board_position = %s")
            params.append(body.board_position)
        if sets:
            sets.append("updated_at = now()")
            params += [property_id, account_id]
            try:
                cur.execute(
                    f"UPDATE property_pipeline SET {', '.join(sets)} "
                    "WHERE property_id = %s AND account_id = %s",
                    params,
                )
            except psycopg.errors.ForeignKeyViolation:
                raise HTTPException(422, "stage not found")
            if stage_changed:
                cur.execute(
                    "INSERT INTO property_pipeline_events "
                    "  (property_id, from_stage_id, to_stage_id, reason, account_id) "
                    "VALUES (%s, %s, %s, 'operator', %s)",
                    (property_id, from_stage_id, body.stage_id, account_id),
                )
                # Re-opening a closed, dismissed deal makes it live again.
                lift_dismissals_of_live_deals(cur, [property_id])
    card = _fetch_card(conn, property_id, account_id)
    assert card is not None
    return card


# --- helpers ---------------------------------------------------------------


def _validate_color(color: str | None) -> None:
    if color is not None and color not in s.PIPELINE_STAGE_COLORS:
        raise HTTPException(422, f"invalid color; pick one of {s.PIPELINE_STAGE_COLORS}")


def _validate_code(code: str | None) -> None:
    """Mirror migration 377's CHECK, so a bad badge is a 422 and not a 500."""
    if code is not None and (code.strip() != code or not code.strip()):
        raise HTTPException(422, "code must not be blank or padded with spaces")


def _slugify(label: str) -> str:
    norm = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    return slug or "stage"


def _unique_key(
    cur: "psycopg.Cursor", label: str, account_id: uuid.UUID,
) -> str:
    base = _slugify(label)
    cur.execute(
        "SELECT lower(key) FROM pipeline_stages "
        "WHERE account_id = %s",
        (account_id,),
    )
    taken = {r[0] for r in cur.fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}_{n}" in taken:
        n += 1
    return f"{base}_{n}"


# The card's delegated stamp (migration 641's ledger key: account_id:property_id, the trigger's
# argument order; the board views spell the same key).
_CARD_STAMP = shares.delegated_stamp(
    "property_pipeline", "pp.account_id::text || ':' || pp.property_id::text", "pp.updated_at",
)


def _fetch_card(
    conn: "psycopg.Connection", property_id: int, account_id: uuid.UUID,
) -> dict[str, Any] | None:
    sql = (
        "SELECT pp.property_id, pp.stage_id, ps.key, ps.label, pp.board_position, "
        "       pp.entered_stage_at, pp.added_at, ps.code, ps.color, "
        f"      {_CARD_STAMP} "
        "FROM property_pipeline pp JOIN pipeline_stages ps ON ps.id = pp.stage_id "
        "WHERE pp.property_id = %s AND pp.account_id = %s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (property_id, account_id))
        row = cur.fetchone()
    if row is None:
        return None
    return {
        "property_id":      int(row[0]),
        "stage_id":         int(row[1]),
        "stage_key":        row[2],
        "stage_label":      row[3],
        "board_position":   float(row[4]) if row[4] is not None else None,
        "entered_stage_at": _iso(row[5]),
        "added_at":         _iso(row[6]),
        # Badge + colour ride along so a surface that only holds the card (the
        # Chrome extension panel) can render the same funnel the SPA does
        # without a second round trip for the stage list.
        "stage_code":       row[7],
        "stage_color":      row[8],
        "edited_by_email":  row[9],
        "edited_at":        _iso(row[10]),
    }


_STAGE_COLUMNS = "id, key, label, position, color, is_terminal, is_entry, code, role"


def _to_stage(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id":          int(row[0]),
        "key":         row[1],
        "label":       row[2],
        "position":    int(row[3]),
        "color":       row[4],
        "is_terminal": bool(row[5]),
        "is_entry":    bool(row[6]),
        "code":        row[7],
        "role":        row[8],
    }


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    return v
