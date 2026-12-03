"""Tips (migration 783, #2722) on the replayed schema, through the real routes logged in as the real `tenant_pool`
role (the birth refuses any other login): a tip with only its type births a bare property, the tip and a card at
the entry stage in one transaction; an account at its lifetime limit of births is refused; another account reads nothing of it; a board share reads it on the board under
the share rules; the property is never served, never stamped, untouched by the maintenance pass and counted by no
Health cell; a merge into an ad's property keeps the tip and the card on the ad's property; edit and delete touch
the tip alone. Runs in CI's migrations lane; every row it commits is deleted on exit."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from api import dependencies as deps  # noqa: E402
from api import main as api_main  # noqa: E402
from api import tips  # noqa: E402
from tests import test_agent_proposals_live as proposals_live  # noqa: E402
from tests._live_property import OP, REQUIRED_DB, _advert, _recompute  # noqa: E402
from tests._tenant_scope import scoped  # noqa: E402
from toolkit.property_identity import merge_property_set  # noqa: E402

pytestmark = REQUIRED_DB

svc = proposals_live.svc
people = proposals_live.people
pool_url = proposals_live.pool_url

BOARD_TIP = "SELECT tip FROM pipeline_board_public WHERE property_id = %s"


@dataclass
class World:
    svc: psycopg.Connection
    people: dict[str, Any]
    client: Callable[[uuid.UUID], TestClient]
    born: list[int] = field(default_factory=list)

    def tip(self, body: dict[str, Any], key: str = "a", act_as: uuid.UUID | None = None) -> dict[str, Any]:
        headers = {"X-Act-As": str(act_as)} if act_as else {}
        response = self.client(self.people[key]).post("/pipeline/tips", json=body, headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        self.born.append(data["property_id"])
        return data

    def one(self, sql: str, *params: Any) -> Any:
        row = self.svc.execute(sql, params).fetchone()
        return row[0] if row else None

    def read_as(self, key: str, sql: str, *params: Any, act_as: uuid.UUID | None = None) -> list[tuple[Any, ...]]:
        with scoped(self.people[key], act_as=act_as) as conn:
            return conn.execute(sql, params).fetchall()


@pytest.fixture()
def w(svc: psycopg.Connection, people: dict[str, Any], pool_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    monkeypatch.setenv("TENANT_POOL_DB_URL", pool_url)

    def client(user: uuid.UUID) -> TestClient:
        api_main.app.dependency_overrides[deps.verify_jwt] = lambda: {"sub": str(user), "role": "authenticated"}
        return TestClient(api_main.app, raise_server_exceptions=False)

    world = World(svc, people, client)
    try:
        yield world
    finally:
        api_main.app.dependency_overrides.pop(deps.verify_jwt, None)
        pids = world.born
        accounts = [people[k] for k in ("a_acc", "b_acc", "c_acc")]
        svc.execute("DELETE FROM pipeline_shares WHERE account_id = ANY(%s)", (accounts,))
        svc.execute("DELETE FROM tip_births WHERE account_id = ANY(%s)", (accounts,))
        svc.execute("DELETE FROM property_tips WHERE property_id = ANY(%s) OR account_id = ANY(%s)", (pids, accounts))
        svc.execute("DELETE FROM property_pipeline_events WHERE property_id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM property_pipeline WHERE property_id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM notification_dispatches WHERE property_id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM property_merge_carries WHERE to_property_id = ANY(%s) OR from_property_id = ANY(%s)",
                    (pids, pids))
        svc.execute("DELETE FROM property_merge_events WHERE survivor_property_id = ANY(%s) "
                    "OR retired_property_id = ANY(%s)", (pids, pids))
        svc.execute("DELETE FROM browse_list WHERE property_id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM broker_book WHERE property_id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM listings WHERE property_id = ANY(%s)", (pids,))
        svc.execute("UPDATE properties SET merged_into = NULL WHERE id = ANY(%s)", (pids,))
        svc.execute("DELETE FROM properties WHERE id = ANY(%s)", (pids,))


def _entry(w: World, key: str = "a") -> int:
    return w.one("SELECT id FROM pipeline_stages WHERE account_id = %s AND is_entry", w.people[f"{key}_acc"])


def test_a_tip_with_only_its_type_births_a_bare_property_a_tip_and_a_card_at_the_entry_stage(w: World) -> None:
    tip = w.tip({"category_main": "byt"})
    pid = tip["property_id"]
    assert {k: tip[k] for k in ("category_main", "category_type", "price_czk", "broker_id", "broker_name",
                                "place_text", "place_level", "place_code", "note")} == {
        "category_main": "byt", "category_type": None, "price_czk": None, "broker_id": None, "broker_name": None,
        "place_text": None, "place_level": None, "place_code": None, "note": None}
    assert tip["card"]["added"] is True and tip["card"]["stage_id"] == _entry(w)
    # The no-ads reset's shape: not on the market, no sources, no pointers, never published.
    assert w.svc.execute(
        "SELECT status, is_active, source_count, all_sources, active_sources, repr_listing_ref_id, "
        "location_listing_ref_id, settled_at FROM properties WHERE id = %s", (pid,)).fetchone() == (
        "active", False, 0, [], [], None, None, None)
    assert w.one("SELECT count(*) FROM listings WHERE property_id = %s", pid) == 0
    assert w.one("SELECT account_id FROM property_tips WHERE id = %s", tip["id"]) == w.people["a_acc"]
    assert w.read_as("a", BOARD_TIP, pid) == [({
        "id": tip["id"], "category_main": "byt", "category_type": None, "price_czk": None, "broker_id": None,
        "broker_name": None, "place_text": None},)]


def test_every_optional_field_lands_and_the_board_shows_it(w: World) -> None:
    broker = w.one("INSERT INTO brokers (display_name) VALUES ('Jana Tipová') RETURNING id")
    try:
        tip = w.tip({"category_main": "dum", "category_type": "prodej", "price_czk": 12_500_000,
                     "broker_id": broker, "broker_name": "Jana Tipová", "place_text": "Dejvice, Praha 6",
                     "place_level": "cast_obce", "place_code": 490067, "note": "  Volal v pondělí  "})
        assert (tip["price_czk"], tip["place_level"], tip["place_code"], tip["note"]) == (
            12_500_000, "cast_obce", 490067, "Volal v pondělí")
        assert w.read_as("a", BOARD_TIP, tip["property_id"]) == [({
            "id": tip["id"], "category_main": "dum", "category_type": "prodej", "price_czk": 12_500_000,
            "broker_id": broker, "broker_name": "Jana Tipová", "place_text": "Dejvice, Praha 6"},)]
        # Rule 25: the place stays on the tip; listing_location gains nothing.
        assert w.one("SELECT count(*) FROM listing_location ll JOIN listings l ON l.id = ll.listing_id "
                     "WHERE l.property_id = %s", tip["property_id"]) == 0
    finally:
        w.svc.execute("DELETE FROM property_tips WHERE broker_id = %s", (broker,))
        w.svc.execute("DELETE FROM brokers WHERE id = %s", (broker,))


def test_a_bad_body_births_nothing(w: World) -> None:
    before = w.one("SELECT max(id) FROM properties")
    me = w.client(w.people["a"])
    for body in ({}, {"category_main": "chata"}, {"category_main": "byt", "category_type": "drazba"},
                 {"category_main": "byt", "price_czk": 0}, {"category_main": "byt", "place_code": 5},
                 {"category_main": "byt", "place_level": "obec", "place_code": 5}):
        assert me.post("/pipeline/tips", json=body).status_code == 422, body
    # A broker that does not exist: the transaction rolls back the birth with the tip.
    assert me.post("/pipeline/tips", json={"category_main": "byt", "broker_id": -1}).status_code == 422
    assert w.one("SELECT count(*) FROM properties WHERE id > %s AND NOT EXISTS "
                 "(SELECT 1 FROM listings l WHERE l.property_id = properties.id) AND source_count = 0", before) == 0


LIMIT_TEXT = "Tento účet už založil 2 tipů, což je limit. Další tip založit nejde, ani po smazání starších."


def test_an_account_at_its_lifetime_limit_is_refused_and_nothing_is_born(
    w: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tips, "TIP_BIRTHS_PER_ACCOUNT", 2)
    me = w.client(w.people["a"])
    first = w.tip({"category_main": "byt"})
    w.tip({"category_main": "dum"})
    # The bound is on tips ever created, not held: deleting one frees no room.
    assert me.delete(f"/pipeline/tips/{first['id']}").status_code == 200
    before = w.svc.execute("SELECT max(id), count(*) FROM properties").fetchone()
    response = me.post("/pipeline/tips", json={"category_main": "byt"})
    assert response.status_code == 409
    assert response.json()["detail"] == LIMIT_TEXT
    assert w.svc.execute("SELECT max(id), count(*) FROM properties").fetchone() == before
    assert w.one("SELECT born FROM tip_births WHERE account_id = %s", w.people["a_acc"]) == 2
    # The limit is per account: another account still adds its own.
    w.tip({"category_main": "byt"}, key="b")


def test_a_birth_that_rolls_back_is_not_counted(w: World) -> None:
    me = w.client(w.people["a"])
    assert me.post("/pipeline/tips", json={"category_main": "byt", "broker_id": -1}).status_code == 422
    assert w.one("SELECT born FROM tip_births WHERE account_id = %s", w.people["a_acc"]) is None


def test_a_delegated_birth_counts_against_the_owner_the_tip_lands_on(w: World) -> None:
    a, c = w.people["a_acc"], w.people["c_acc"]
    w.svc.execute("INSERT INTO pipeline_shares (account_id, recipient_account_id, mode) VALUES (%s, %s, 'edit')",
                  (a, c))
    w.tip({"category_main": "byt"}, key="c", act_as=a)
    assert w.one("SELECT born FROM tip_births WHERE account_id = %s", a) == 1
    assert w.one("SELECT born FROM tip_births WHERE account_id = %s", c) is None


def test_two_births_at_the_edge_cannot_both_pass(w: World) -> None:
    """The counter's conflict path locks the account's row: the second waits, re-reads and is refused."""
    w.tip({"category_main": "byt"})
    account = w.people["a_acc"]
    sql = ("INSERT INTO tip_births AS b (account_id, born) SELECT %s, 1 WHERE 2 >= 1 "
           "ON CONFLICT (account_id) DO UPDATE SET born = b.born + 1 WHERE b.born < 2 RETURNING b.born")
    body = w.one("SELECT prosrc FROM pg_proc WHERE proname = 'birth_tip_property'")
    assert "on conflict (account_id) do update set born = b.born + 1 where b.born < p_limit" in body
    done: list[Any] = []
    dsn, password = w.svc.info.dsn, w.svc.info.password
    with psycopg.connect(dsn, password=password) as first, psycopg.connect(dsn, password=password) as second:
        assert first.execute(sql, (account,)).fetchone() == (2,)
        racer = threading.Thread(target=lambda: done.append(second.execute(sql, (account,)).fetchone()))
        racer.start()
        racer.join(0.5)
        assert racer.is_alive(), "the second birth must wait for the first one's row lock"
        first.commit()
        racer.join(10)
        second.commit()
    assert done == [None]
    assert w.one("SELECT born FROM tip_births WHERE account_id = %s", account) == 2


def test_the_birth_refuses_every_login_but_the_pool(w: World) -> None:
    call = "SELECT birth_tip_property(%s, 2000)"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        w.svc.execute(call, (w.people["a_acc"],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege), scoped(w.people["a"], method="POST") as conn:
        conn.execute(call, (w.people["a_acc"],))
    # The ledger is closed to the browser role: no policy, no grant.
    with pytest.raises(psycopg.errors.InsufficientPrivilege), scoped(w.people["a"]) as conn:
        conn.execute("SELECT born FROM tip_births")


def test_another_account_reads_and_touches_nothing_of_the_tip(w: World) -> None:
    tip = w.tip({"category_main": "byt", "place_text": "Karlín", "note": "soukromé"})
    for key in ("b", "c"):
        assert w.read_as(key, "SELECT count(*) FROM property_tips") == [(0,)]
        assert w.read_as(key, BOARD_TIP, tip["property_id"]) == []
        them = w.client(w.people[key])
        assert them.get(f"/pipeline/tips/{tip['id']}").status_code == 404
        assert them.patch(f"/pipeline/tips/{tip['id']}", json={"note": "cizí"}).status_code == 404
        assert them.delete(f"/pipeline/tips/{tip['id']}").status_code == 404
    assert w.one("SELECT note FROM property_tips WHERE id = %s", tip["id"]) == "soukromé"


def test_a_read_share_sees_the_tip_on_the_board_and_an_edit_share_writes_one_as_the_owner(w: World) -> None:
    a, b, c = w.people["a_acc"], w.people["b_acc"], w.people["c_acc"]
    w.svc.execute("INSERT INTO pipeline_shares (account_id, recipient_account_id, mode) "
                  "VALUES (%s, %s, 'read'), (%s, %s, 'edit')", (a, b, a, c))
    tip = w.tip({"category_main": "pozemek", "place_text": "Řevnice"})
    assert w.read_as("b", "SELECT tip ->> 'place_text' FROM pipeline_board_public WHERE property_id = %s",
                     tip["property_id"], act_as=a) == [("Řevnice",)]
    reader = w.client(w.people["b"])
    assert reader.get(f"/pipeline/tips/{tip['id']}", headers={"X-Act-As": str(a)}).status_code == 200
    assert reader.patch(f"/pipeline/tips/{tip['id']}", json={"note": "b"},
                        headers={"X-Act-As": str(a)}).status_code == 404
    assert reader.post("/pipeline/tips", json={"category_main": "byt"},
                       headers={"X-Act-As": str(a)}).status_code == 403

    theirs = w.tip({"category_main": "komercni"}, key="c", act_as=a)
    assert w.one("SELECT account_id FROM property_tips WHERE id = %s", theirs["id"]) == a
    assert w.one("SELECT stage_id FROM property_pipeline WHERE account_id = %s AND property_id = %s",
                 a, theirs["property_id"]) == _entry(w)
    assert w.one("SELECT count(*) FROM property_pipeline WHERE account_id = %s AND property_id = %s",
                 c, theirs["property_id"]) == 0
    assert w.one("SELECT count(*) FROM delegated_edits WHERE owner_account_id = %s AND relation = 'property_tips' "
                 "AND row_key = %s AND op = 'insert'", a, str(theirs["id"])) == 1


def test_a_tips_property_is_never_served_stamped_or_changed_by_maintenance(w: World) -> None:
    from scripts.recompute_property_stats import _RECONCILE_CHILDLESS_SQL, _settle_fresh, properties_changed

    tip = w.tip({"category_main": "byt", "place_text": "Brno"})
    pid = tip["property_id"]
    before = w.svc.execute("SELECT to_jsonb(p) - 'updated_at' FROM properties p WHERE id = %s", (pid,)).fetchone()[0]
    _settle_fresh(w.svc)  # the stamp proper is pinned by test_publication_settle_live (an ad-less row is never stamped)
    with w.svc.transaction():
        properties_changed(w.svc, [pid])
    with w.svc.transaction():
        assert w.svc.execute(_RECONCILE_CHILDLESS_SQL + " AND p.id = %(pid)s", {"pid": pid}).rowcount == 0
    after = w.svc.execute("SELECT to_jsonb(p) - 'updated_at' FROM properties p WHERE id = %s", (pid,)).fetchone()[0]
    assert after == before and after["settled_at"] is None and after["status"] == "active"
    for relation in ("browse_projection", "browse_list"):
        assert w.one(f"SELECT count(*) FROM {relation} WHERE property_id = %s", pid) == 0, relation
    # The card is still on the board, the tip still on it.
    assert w.read_as("a", "SELECT tip ->> 'id' FROM pipeline_board_public WHERE property_id = %s", pid) == [
        (str(tip["id"]),)]


def test_no_health_cell_counts_a_tip(w: World) -> None:
    from scripts.checks.dedup import _HELD_SQL
    from scripts.checks.publishing import _STOCK_SQL
    from scripts.checks.quality import _LOCATION_STOCK_SQL

    def cells() -> tuple[Any, ...]:
        fleet = [r for r in w.svc.execute(_STOCK_SQL).fetchall() if r[0] is None]
        held = w.svc.execute(_HELD_SQL, {"hours": 24}).fetchone()[0]
        # The counted cells only: the backlog and registry ages move with the clock.
        location = sorted(map(str, (r for r in w.svc.execute(_LOCATION_STOCK_SQL).fetchall()
                                    if r[2] not in ("backlog_s", "registry_stale"))))
        return fleet, held, location

    before = cells()
    tip = w.tip({"category_main": "byt"})
    # A day old, as a tip waiting for its ad is: still nothing counts it.
    w.svc.execute("UPDATE properties SET first_seen_at = now() - interval '3 days', "
                  "created_at = now() - interval '3 days' WHERE id = %s", (tip["property_id"],))
    assert cells() == before


def test_a_merge_into_the_ads_property_keeps_the_tip_and_the_card_there(w: World) -> None:
    tip = w.tip({"category_main": "byt", "place_text": "Vinohrady"})
    retired = tip["property_id"]
    # The ad appears AFTER the tip, its property not yet published: the realistic order.
    survivor = w.one("INSERT INTO properties DEFAULT VALUES RETURNING id")
    w.born.append(survivor)
    with w.svc.cursor() as cur:
        _advert(cur, survivor, source="idnes")
        _recompute(cur, survivor)
    assert w.one("SELECT first_seen_at > (SELECT first_seen_at FROM properties WHERE id = %s) "
                 "FROM properties WHERE id = %s", retired, survivor)
    out = merge_property_set(w.svc, [retired, survivor], source="operator", reason="manual_subset", decided_by=OP)
    assert (out["data"]["survivor_id"], out["data"]["retired_ids"]) == (survivor, [retired])
    assert w.one("SELECT status FROM properties WHERE id = %s", retired) == "merged_away"
    assert w.one("SELECT property_id FROM property_tips WHERE id = %s", tip["id"]) == survivor
    assert w.one("SELECT stage_id FROM property_pipeline WHERE account_id = %s AND property_id = %s",
                 w.people["a_acc"], survivor) == _entry(w)
    assert w.read_as("a", "SELECT tip ->> 'place_text', category_main FROM pipeline_board_public "
                     "WHERE property_id = %s", survivor) == [("Vinohrady", "byt")]
    # The tip's property was never published, so the merge publishes nothing early.
    assert w.one("SELECT settled_at FROM properties WHERE id = %s", survivor) is None


def test_the_owner_edits_and_deletes_the_tip_and_the_property_and_card_stay(w: World) -> None:
    tip = w.tip({"category_main": "byt", "price_czk": 5_000_000, "note": "první"})
    me = w.client(w.people["a"])
    response = me.patch(f"/pipeline/tips/{tip['id']}", json={"category_type": "pronajem", "price_czk": None,
                                                              "place_text": "Smíchov"})
    assert response.status_code == 200, response.text
    edited = response.json()["data"]
    assert (edited["category_type"], edited["price_czk"], edited["place_text"], edited["note"]) == (
        "pronajem", None, "Smíchov", "první")
    assert me.patch(f"/pipeline/tips/{tip['id']}", json={"category_main": None}).status_code == 422
    assert me.patch(f"/pipeline/tips/{tip['id']}", json={"place_level": "obec"}).status_code == 422
    assert me.patch(f"/pipeline/tips/{tip['id']}", json={}).status_code == 422
    assert me.get(f"/pipeline/tips/{tip['id']}").json()["data"]["place_text"] == "Smíchov"

    response = me.delete(f"/pipeline/tips/{tip['id']}")
    assert response.status_code == 200 and response.json() == {"deleted": True, "property_id": tip["property_id"]}
    assert w.one("SELECT count(*) FROM property_tips WHERE id = %s", tip["id"]) == 0
    assert w.one("SELECT status FROM properties WHERE id = %s", tip["property_id"]) == "active"
    assert w.one("SELECT stage_id FROM property_pipeline WHERE account_id = %s AND property_id = %s",
                 w.people["a_acc"], tip["property_id"]) == _entry(w)
    assert me.delete(f"/pipeline/tips/{tip['id']}").status_code == 404


def test_removing_the_card_takes_the_tip_with_it_and_leaves_the_property(w: World) -> None:
    """A tip is reached only through its card: with the card gone it would be a row nobody can open."""
    tip = w.tip({"category_main": "byt"})
    me = w.client(w.people["a"])
    response = me.delete(f"/pipeline/cards/{tip['property_id']}")
    assert response.status_code == 200, response.text
    assert w.one("SELECT count(*) FROM property_tips WHERE id = %s", tip["id"]) == 0
    assert w.one("SELECT status FROM properties WHERE id = %s", tip["property_id"]) == "active"
