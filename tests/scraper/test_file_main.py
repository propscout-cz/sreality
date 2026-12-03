"""The eleventh portal's adapter (scraper/file_main.py) and client (scraper/file_client.py) on the shared
runner: the documents table is the index, an ended document is nominated and its record answers gone."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

pytest.importorskip("pypdf")

from scraper import db, jobs, portal_runner  # noqa: E402
from scraper.file_client import FileClient  # noqa: E402
from scraper.file_main import SOURCE, Document, FilePortal, main, read_document  # noqa: E402
from scraper.portal import default_config  # noqa: E402
from scraper.portal_base import ListingGoneError  # noqa: E402
from scraper.portal_runner import DrainItem  # noqa: E402
from scraper.scraped_listing import ScrapedListing  # noqa: E402
from tests._pdf import expose, scan  # noqa: E402

LIVE, ENDED = "1" * 64, "2" * 64
ANCHOR = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)


def _portal() -> FilePortal:
    return FilePortal(default_config(SOURCE))


class _Cur:
    def __init__(self, conn: "_Conn") -> None:
        self.conn, self._rows = conn, []

    def __enter__(self) -> "_Cur":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.conn.executed.append((sql, params))
        text = " ".join(sql.split())
        if text.startswith("SELECT sha256, storage_key FROM documents WHERE ended_at IS NULL"):
            self._rows = [(sha, f"documents/{sha}.pdf") for sha, ended in self.conn.documents.items()
                          if ended is None]
        elif text.startswith("SELECT storage_key, filename, ended_at FROM documents"):
            sha = params[0]
            self._rows = ([(f"documents/{sha}.pdf", "nabidka.pdf", self.conn.documents[sha])]
                          if sha in self.conn.documents else [])
        else:
            self._rows = self.conn.rows

    def fetchone(self) -> Any:
        if self._rows is self.conn.rows:
            return (self.conn.active,)
        return self._rows[0] if self._rows else None

    def fetchall(self) -> Any:
        return self._rows


class _Conn:
    def __init__(self, documents: dict[str, datetime | None], rows: list[tuple[Any, ...]] | None = None,
                 active: int = 0) -> None:
        self.documents, self.rows, self.active = documents, rows or [], active
        self.executed: list[tuple[str, Any]] = []
        self.closed = False

    def cursor(self) -> _Cur:
        return _Cur(self)

    def close(self) -> None:
        self.closed = True


# --- the config and the walk ---------------------------------------------------------------------


def test_the_config_is_one_agenda_with_the_shared_limiter_and_the_walk_runs_on_the_runner() -> None:
    config = default_config(SOURCE)
    assert config.categories == [{"agenda": "all"}] and config.supports_complete_walk
    assert config.limits.shared_rate_limiter is True and config.limits.detail_workers == 2
    portal = _portal()
    assert getattr(portal, "indexless", False) is False and portal.index_is_ours is True
    assert portal.category_labels(config.categories[0]) == (None, None)
    walk = next(j for j in jobs.declared() if j.name == f"{jobs.WALK_PREFIX}{SOURCE}")
    assert walk.host == jobs.RUNNER and walk.argv == ("scraper.file_main", "--index-only")
    assert walk in jobs.runner_jobs() and walk.every_s == 6 * 3600


def test_the_walk_sees_the_live_documents_and_reaches_the_end(monkeypatch) -> None:
    conn = _Conn({LIVE: None, ENDED: ANCHOR})
    seen: list[Any] = []
    monkeypatch.setattr(portal_runner, "reconcile_sightings",
                        lambda c, src, sightings, *, min_change_pct, **k: seen.append((src, dict(sightings)))
                        or {"found_new": 0, "enqueued": 0})
    ids, counts, declared, pages, reached = _portal().walk_category({"agenda": "all"}, conn, False, None)
    assert (ids, declared, pages, reached) == ({LIVE}, 1, 1, True)
    assert seen == [(SOURCE, {LIVE: (f"documents/{LIVE}.pdf", None)})]


def test_an_ended_document_is_nominated_at_verify(monkeypatch) -> None:
    """The live document is a sighting; the ended one's ad is an orphan of the finished cycle."""
    nominated = [(ENDED, f"https://app.propscout.cz/dokument/{ENDED}", None)]
    conn = _Conn({LIVE: None, ENDED: ANCHOR}, rows=nominated, active=2)
    queued: list[Any] = []
    monkeypatch.setattr(portal_runner.db, "enqueue_presence_checks",
                        lambda c, src, cm, ct, cands, *, active_rows, subtype=None:
                        queued.append((src, cm, ct, cands, active_rows)) or (len(cands), 0))
    monkeypatch.setattr(portal_runner.db, "walk_ledger", lambda *_a: (ANCHOR, []))
    monkeypatch.setattr(portal_runner.db, "index_summary_native", lambda *a: {})
    monkeypatch.setattr(portal_runner.db, "enqueue_detail", lambda c, src, entries: len(entries))
    monkeypatch.setattr(portal_runner.db, "rearm_sighted_given_up", lambda *a: 0)
    portal = _portal()
    monkeypatch.setattr(portal, "connect_index", lambda: conn)
    rc, agg = portal_runner.run_index_walk(portal, dry_run=False)
    assert rc == 0 and conn.closed
    assert queued == [(SOURCE, None, "", nominated, 2)]
    unit, orphans = agg["by_category"]
    assert (unit["collected"], unit["walk_reached_end"], orphans["walk_reached_end"]) == (1, True, True)
    assert orphans["listings_to_verify"] == 1
    presence_sql, params = conn.executed[-1]
    assert params == (SOURCE, ANCHOR) and db.NOMINABLE_PREDICATE in presence_sql


def test_an_empty_index_still_nominates_because_the_table_is_ours(monkeypatch) -> None:
    """The operator ended the only document: the walk sees nothing, and its record still decides."""
    conn = _Conn({ENDED: ANCHOR}, rows=[(ENDED, None, None)], active=1)
    queued: list[Any] = []
    monkeypatch.setattr(portal_runner.db, "enqueue_presence_checks",
                        lambda c, src, cm, ct, cands, *, active_rows, subtype=None:
                        queued.append(cands) or (len(cands), 0))
    monkeypatch.setattr(portal_runner.db, "walk_ledger", lambda *_a: (ANCHOR, []))
    portal = _portal()
    monkeypatch.setattr(portal, "connect_index", lambda: conn)
    portal_runner.run_index_walk(portal, dry_run=False)
    assert queued == [[(ENDED, None, None)]]


def test_a_walk_whose_budget_is_already_spent_nominates_nothing(monkeypatch) -> None:
    conn = _Conn({LIVE: None})
    assert _portal().walk_category({"agenda": "all"}, conn, False, None, deadline=0.0)[4] is False
    assert conn.executed == []


def test_a_probe_run_by_hand_finds_nothing() -> None:
    """The worker never probes this portal (tests/scraper/test_realtime_worker.py); the shared probe still runs."""
    portal = _portal()
    assert portal.probe_category({"agenda": "all"}, None, True, None, 3)[:4] == (
        set(), {"found_new": 0, "enqueued": 0}, 0, 0)


def test_the_cli_dry_run_writes_nothing(monkeypatch) -> None:
    monkeypatch.setattr(db, "connect", lambda *a, **k: pytest.fail("a dry run touched the DB"))
    assert main(["--index-only", "--dry-run", "--max-seconds", "10"]) == 0


# --- the record decides --------------------------------------------------------------------------


class _Client:
    def __init__(self, data: bytes | Exception) -> None:
        self.data, self.fetched, self.stored = data, [], []

    def fetch_document(self, key: str) -> bytes:
        self.fetched.append(key)
        if isinstance(self.data, Exception):
            raise self.data
        return self.data

    def store_photo(self, key: str, data: bytes, content_type: str) -> None:
        self.stored.append((key, content_type))


def _with_documents(portal: FilePortal, documents: dict[str, datetime | None]) -> FilePortal:
    portal.document = lambda sha: read_document(_Conn(documents), sha)  # type: ignore[method-assign]
    return portal


def test_the_row_reader_says_gone_for_an_ended_or_missing_document() -> None:
    conn = _Conn({LIVE: None, ENDED: ANCHOR})
    assert read_document(conn, LIVE) == Document(f"documents/{LIVE}.pdf", "nabidka.pdf", None)
    for sha in (ENDED, "3" * 64):
        with pytest.raises(ListingGoneError):
            read_document(conn, sha)


@pytest.mark.parametrize("sha", [ENDED, "3" * 64])
def test_an_ended_or_unknown_document_is_gone_and_nothing_is_fetched(sha: str) -> None:
    client = _Client(expose())
    item = _with_documents(_portal(), {LIVE: None, ENDED: ANCHOR}).fetch_detail(client, sha, None)
    assert item == DrainItem(native_id=sha, kind="gone", observation_id=item.observation_id)
    assert client.fetched == [] and client.stored == []


def test_a_live_document_is_an_ordinary_ad_with_its_photos_stored_once() -> None:
    client = _Client(expose())
    item = _with_documents(_portal(), {LIVE: None}).fetch_detail(client, LIVE, "ignored")
    assert item.kind == "ok" and client.fetched == [f"documents/{LIVE}.pdf"]
    listing = item.payload["listing"]
    assert isinstance(listing, ScrapedListing)
    assert (listing.source, listing.source_id_native) == ("file", LIVE)
    assert item.payload["url"] == listing.source_url == f"https://app.propscout.cz/dokument/{LIVE}"
    assert item.payload["status"] == 200 and '"sha256"' in item.payload["html"]
    assert client.stored == [(f"doc/{LIVE}/1.jpg", "image/jpeg"), (f"doc/{LIVE}/2.jpg", "image/jpeg")]
    assert not portal_runner.content_free(item.payload)


@pytest.mark.parametrize("data", [RuntimeError("R2 down"), b"not a pdf"])
def test_a_storage_or_parse_failure_is_an_error_the_queue_counts(data: Any) -> None:
    item = _with_documents(_portal(), {LIVE: None}).fetch_detail(_Client(data), LIVE, None)
    assert item.kind == "error" and item.error


def test_a_scan_in_the_index_is_an_error_never_an_empty_ad() -> None:
    item = _with_documents(_portal(), {LIVE: None}).fetch_detail(_Client(scan()), LIVE, None)
    assert item.kind == "error" and "no text layer" in item.error


def test_the_shared_flush_stages_the_text_and_writes_the_listing(monkeypatch) -> None:
    from scraper import listing_write

    item = _with_documents(_portal(), {LIVE: None}).fetch_detail(_Client(expose()), LIVE, None)
    staged, written = [], []
    monkeypatch.setattr(db, "upsert_portal_raw_page", lambda conn, **k: staged.append(k) or 7)
    monkeypatch.setattr(db, "mark_portal_page_parsed", lambda conn, page_id: None)
    monkeypatch.setattr(listing_write, "write_listings", lambda conn, writes: written.extend(writes) or [])
    _portal().write_details(object(), [item])
    assert staged[0]["source"] == "file" and staged[0]["page_kind"] == "detail"
    assert staged[0]["html"] == item.payload["html"]
    assert [w.source_id_native for w in written] == [LIVE]
    assert [r["url"] for r in written[0].images] == item.payload["listing"].raw["image_urls"]


# --- the client ----------------------------------------------------------------------------------


class _Bucket:
    def __init__(self) -> None:
        self.gets, self.puts = [], []

    def download_bytes(self, key: str) -> bytes:
        self.gets.append(key)
        return b"%PDF-1.7"

    def upload_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> None:
        self.puts.append((key, content_type))


class _Limiter:
    def __init__(self) -> None:
        self.acquired = 0

    def acquire(self) -> None:
        self.acquired += 1


def test_the_client_reads_by_key_under_the_drain_limiter_and_stores_only_photo_keys() -> None:
    bucket, limiter = _Bucket(), _Limiter()
    client = FileClient(limiter=limiter, store=bucket)  # type: ignore[arg-type]
    assert client.fetch_document(f"documents/{LIVE}.pdf") == b"%PDF-1.7"
    assert bucket.gets == [f"documents/{LIVE}.pdf"] and limiter.acquired == 1
    client.store_photo(f"doc/{LIVE}/1.jpg", b"x", "image/png")
    assert bucket.puts == [(f"doc/{LIVE}/1.jpg", "image/png")]
    with pytest.raises(ValueError):
        client.store_photo(f"documents/{LIVE}.pdf", b"x", "application/pdf")
