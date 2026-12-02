"""Migration 750's rails, offline: the eleventh portal `file` — its index table, its portals row, its date, and the
two Browse bodies restated with one line each from the newest files on main (748's view, 658's rebuild).

What only the text can show: both bodies are exactly their predecessors plus the named lines, the gates name the
predecessor's md5 and this file's own, the table widens before the view under the rebuild key, the documents table
is RLS-on with a six-column browser read and no browser write, and nothing is dropped. The replayed catalog is
checked by the file's own $post$ (CI's migrations lane, scripts/local_pg.sh) and tests/test_portal_rule.py."""

from __future__ import annotations

import hashlib
import re

from tests.migration_defs import MIGRATIONS, latest_definition
from tests.test_browse_read_path_guardrail import _latest_migration_defining

NAME = "750_file_portal.sql"
SQL = (MIGRATIONS / NAME).read_text(encoding="utf-8")
CODE = re.sub(r"--[^\n]*", "", SQL)
S748 = (MIGRATIONS / "748_publication_stamp_browse.sql").read_text(encoding="utf-8")
S658 = (MIGRATIONS / "658_rebuild_browse_list_without_notice.sql").read_text(encoding="utf-8")
STREET = '      ll.street_name collate "cs-CZ-x-icu" as street_name'
INDEX = ("  execute 'create index browse_list_next_newest_ad_at_file_idx on browse_list_next (category_main, "
         "category_type, newest_ad_at_file desc, property_id desc) where newest_ad_at_file is not null';\n")
RENAME = ("  execute 'alter index browse_list_next_newest_ad_at_file_idx rename to "
          "browse_list_newest_ad_at_file_idx';\n")


def _view(text: str) -> str:
    return re.search(r"create or replace view browse_projection as\n(.*?\n  ;\n)", text, re.S).group(1)


def _function(text: str) -> str:
    at = text.index("create or replace function public.rebuild_browse_list(")
    return text[at: text.index("$function$;", at) + len("$function$;")]


def _md5(statement: str) -> str:
    return hashlib.md5(statement.split("$function$")[1].encode()).hexdigest()


def _block(tag: str) -> str:
    return SQL[SQL.index(f"do ${tag}$"): SQL.index(f"${tag}$;")]


def test_this_file_is_the_newest_definition_of_both_bodies() -> None:
    assert _latest_migration_defining("browse_projection").name == NAME
    assert latest_definition("rebuild_browse_list").name == NAME


def test_the_view_is_748s_body_plus_the_file_date_last() -> None:
    """748's WHERE reads the publication stamp alone (rule 16); a body copied from an older file would serve a
    property the engine has not read yet."""
    from toolkit.publication import PUBLISHED_PREDICATE

    mine = _view(SQL)
    assert mine.replace(f"{STREET},\n      p.newest_ad_at_file\n", f"{STREET}\n") == _view(S748)
    assert f"and {PUBLISHED_PREDICATE}\n" in mine and "first_seen_at + interval" not in mine


def test_the_rebuild_is_658s_body_plus_the_eleventh_index_built_and_renamed() -> None:
    web_index = INDEX.replace("file", "web")
    web_rename = RENAME.replace("file", "web")
    assert _function(SQL) == _function(S658).replace(web_index, web_index + INDEX).replace(
        web_rename, web_rename + RENAME)


def test_the_gates_name_the_predecessors_and_this_files_own_bodies() -> None:
    pre, post = _block("pre"), _block("post")
    assert _md5(_function(S658)) in pre and _md5(_function(SQL)) in pre
    assert _md5(_function(SQL)) in post
    view_md5s = re.findall(r"'([0-9a-f]{32})'", pre)
    assert len(set(view_md5s)) == 4   # 748's view, this file's view, 658's rebuild, this file's rebuild
    lock = _block("lock")
    assert set(re.findall(r"'([0-9a-f]{32})'", lock)) <= set(view_md5s)
    own_view = [m for m in re.findall(r"'([0-9a-f]{32})'", post) if m != _md5(_function(SQL))]
    assert len(set(own_view)) == 1 and own_view[0] in pre


def test_the_index_and_the_row_land_before_the_read_model_under_the_rebuild_key() -> None:
    at = CODE.index
    assert (at("set lock_timeout = '6s';") < at("do $pre$") < at("begin;") < at("create table if not exists public.documents")
            < at("insert into public.portals") < at("add column if not exists newest_ad_at_file") < at("commit;"))
    tx2 = CODE[CODE.index("commit;") + len("commit;"):]
    assert (tx2.index("begin;") < tx2.index("pg_advisory_xact_lock(hashtext('rebuild_browse_list'))")
            < tx2.index("alter table public.browse_list add column if not exists newest_ad_at_file timestamptz;")
            < tx2.index("create or replace view browse_projection as")
            < tx2.index("create or replace function public.rebuild_browse_list()")
            < tx2.index("do $post$") < tx2.rindex("commit;"))


def test_the_documents_table_is_the_indexes_shape_rls_on_read_only_to_the_browser() -> None:
    table = re.search(r"create table if not exists public\.documents \((.*?)\n\);", CODE, re.S).group(1)
    columns = [line.split()[0] for line in table.strip().splitlines()]
    assert columns == ["sha256", "storage_key", "filename", "mime_type", "byte_size", "uploaded_by_account_id",
                       "uploaded_at", "ended_at"]
    assert "primary key check (sha256 ~ '^[0-9a-f]{64}$')" in table
    assert "alter table public.documents enable row level security;" in CODE
    assert "revoke all on public.documents from anon, authenticated;" in CODE
    assert ("grant select (sha256, filename, mime_type, byte_size, uploaded_at, ended_at) on public.documents "
            "to authenticated;") in CODE
    assert "create policy documents_read on public.documents for select to authenticated using (true);" in CODE
    assert not re.search(r"grant (?:insert|update|delete|all)[^;]*documents", CODE)


def test_the_portals_row_mirrors_webs() -> None:
    row = re.search(r"insert into public\.portals.*?values\s*\((.*?)\)\s*on conflict \(source\) do nothing;",
                    CODE, re.S).group(1)
    assert row.split(",")[0:4] == ["'file'", " 'Soubor'", " 'scraper'", " null"]
    assert '"shared_rate_limiter": true' in row


def test_750_is_additive() -> None:
    """The rebuild's own body drops and refills its table every run (658's); nothing else drops anything."""
    outside = CODE.replace(_function(CODE), "").lower().replace("on delete set null", "")
    assert not re.search(r"\b(drop|truncate|delete from|rename column|cascade)\b", outside)
