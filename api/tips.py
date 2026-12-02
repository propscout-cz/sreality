"""A tip (migration 783, #2722, operator ruling 2026-12-02): an account's private record of a property
coming to market before any ad exists, shown as a card on its pipeline board. Never market data.

Creating one is ONE transaction: rule 15's second birth path (`birth_tip_property()`, which only this
module calls) births a bare property with no ad, the tip row is written on it, and the card is added at
the account's entry stage by `api.pipeline.add_card` itself. The place is the operator's text (plus the
picked register unit), stored on the tip, never in `listing_location` (rule 25).

Edit and delete are scoped by the table's policy alone (RLS, like a note's). Deleting a tip removes the
tip row only: its property stays (rule 3) and so does its card, which the operator closes into a terminal
stage like any other deal (rule 22).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import psycopg
from fastapi import HTTPException

from api import pipeline
from api import schemas as s

# Rule 15's second birth path; tests/test_recompute_property_stats.py pins this module as its only caller.
TIP_BIRTH_SQL = "SELECT birth_tip_property()"

# An abuse rail, not a plan limit: any signed-in user may keep tips, and each one births a property for good (rule 3).
TIPS_PER_ACCOUNT = 500

_FIELDS = ("category_main", "category_type", "price_czk", "broker_id", "broker_name",
           "place_text", "place_level", "place_code", "note")
_RETURNING = f"RETURNING id, property_id, {', '.join(_FIELDS)}, created_at, updated_at"

_INSERT_SQL = (
    f"INSERT INTO property_tips (account_id, property_id, {', '.join(_FIELDS)}) "
    f"VALUES (%(account_id)s, %(property_id)s, {', '.join(f'%({f})s' for f in _FIELDS)}) {_RETURNING}"
)
_SELECT_SQL = (
    f"SELECT id, property_id, {', '.join(_FIELDS)}, created_at, updated_at FROM property_tips WHERE id = %s"
)
_DELETE_SQL = "DELETE FROM property_tips WHERE id = %s RETURNING property_id"


def create_tip(
    conn: psycopg.Connection, body: s.CreateTipIn, *, account_id: uuid.UUID,
) -> dict[str, Any]:
    """Birth the property, write the tip and add its card at the entry stage, all or nothing."""
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # Counted before the birth, so a refusal births nothing.
                cur.execute("SELECT count(*) FROM property_tips WHERE account_id = %s", (account_id,))
                if cur.fetchone()[0] >= TIPS_PER_ACCOUNT:
                    raise HTTPException(409, f"Máte {TIPS_PER_ACCOUNT} tipů, víc jich uložit nejde. "
                                             "Smažte ty, které už nepotřebujete.")
                cur.execute(TIP_BIRTH_SQL)
                property_id = int(cur.fetchone()[0])
                cur.execute(_INSERT_SQL, {**body.model_dump(include=set(_FIELDS)),
                                          "account_id": account_id, "property_id": property_id})
                row = cur.fetchone()
            card = pipeline.add_card(
                conn, s.AddPipelineCardIn(property_id=property_id), account_id=account_id)
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(422, "broker not found")
    return {"data": {**_to_tip(row), "card": card}}


def get_tip(conn: psycopg.Connection, tip_id: int) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(_SELECT_SQL, (tip_id,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "tip not found")
    return {"data": _to_tip(row)}


def update_tip(conn: psycopg.Connection, tip_id: int, body: s.UpdateTipIn) -> dict[str, Any]:
    """Replace the fields sent (null clears one); the UPDATE is the ownership gate (RLS)."""
    sent = [f for f in _FIELDS if f in body.model_fields_set]
    if not sent:
        raise HTTPException(422, "nothing to update")
    values = body.model_dump(include=set(sent))
    assignments = ", ".join(f"{f} = %({f})s" for f in sent)
    sql = f"UPDATE property_tips SET {assignments}, updated_at = now() WHERE id = %(id)s {_RETURNING}"
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(sql, {**values, "id": tip_id})
            row = cur.fetchone()
    except psycopg.errors.CheckViolation:
        raise HTTPException(422, "a picked place needs its text, its level and its code together")
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(422, "broker not found")
    if row is None:
        raise HTTPException(404, "tip not found")
    return {"data": _to_tip(row)}


def delete_tip(conn: psycopg.Connection, tip_id: int) -> dict[str, Any]:
    """Remove the tip row only: the property and its card stay."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(_DELETE_SQL, (tip_id,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "tip not found")
    return {"deleted": True, "property_id": int(row[0])}


def _to_tip(row: tuple[Any, ...]) -> dict[str, Any]:
    tip: dict[str, Any] = {"id": int(row[0]), "property_id": int(row[1])}
    tip.update(zip(_FIELDS, row[2:2 + len(_FIELDS)]))
    created_at, updated_at = row[2 + len(_FIELDS):]
    tip["created_at"] = _iso(created_at)
    tip["updated_at"] = _iso(updated_at)
    return tip


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value
