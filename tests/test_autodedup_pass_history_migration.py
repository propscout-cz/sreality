"""Shape gate for migration 789: the real-time lane's pass history (PROGRAM.md E1006).

Offline, no DB. The generic RLS/grant rails see every statement; this file checks what they
cannot know: the table stays inside schema `autodedup` (ruling D8), it is append-only by shape
(an identity key, no natural one a writer could conflict on) and it says it is ephemeral.
"""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_MIGRATION = _ROOT / "migrations" / "789_autodedup_pass_history.sql"


def _code() -> str:
    body = "\n".join(line.split("--")[0]
                     for line in _MIGRATION.read_text(encoding="utf-8").lower().splitlines())
    return re.sub(r"\s+", " ", body)


def test_the_migration_touches_only_schema_autodedup() -> None:
    assert _MIGRATION.is_file()
    code = _code()
    assert re.findall(r"create table if not exists (\S+)", code) == ["autodedup.rt_pass_history"]
    for table in re.findall(r"alter table (\S+)", code) + re.findall(r" on (\S+) from", code):
        assert table == "autodedup.rt_pass_history", table


def test_it_is_additive_and_idempotent() -> None:
    code = _code()
    assert "drop " not in code and "delete from" not in code and "truncate" not in code
    assert re.findall(r"create table (\S+)", code) == ["if"]
    assert re.findall(r"create index (\S+)", code) == ["if"]
    assert "set lock_timeout = '5s';" in code and "reset lock_timeout;" in code
    assert "set local" not in code


def test_a_row_is_one_pass_keyed_by_an_identity_and_read_by_its_end() -> None:
    code = _code()
    assert "id bigint generated always as identity primary key" in code
    assert "ended_at timestamptz not null default now()" in code
    assert "details jsonb not null" in code
    # A pass with no counts (deadline, stopping, lease lost) stores NULL, never a false 0.
    assert "claimed integer," in code and "pairs_to_decide integer," in code
    assert "on autodedup.rt_pass_history (ended_at);" in code
    assert "unique" not in code


def test_rls_is_on_and_the_browser_roles_are_revoked() -> None:
    code = _code()
    assert "alter table autodedup.rt_pass_history enable row level security;" in code
    assert "revoke all on autodedup.rt_pass_history from anon, authenticated;" in code
    assert ("revoke all on sequence autodedup.rt_pass_history_id_seq from anon, authenticated;"
            in code)
    assert "create policy" not in code and "grant " not in code


def test_the_table_says_it_is_ephemeral() -> None:
    sql = _MIGRATION.read_text(encoding="utf-8").lower()
    assert "comment on table autodedup.rt_pass_history is" in sql
    assert "ephemeral" in sql and "30 days" in sql
