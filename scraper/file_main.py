"""Orchestrator for the eleventh portal, `file` — a document an operator uploads — on the shared framework.

Runnable as `python -m scraper.file_main`. `file` is a portal like the ten (rule 21): a client
(`file_client`, R2 only), a parser (`file_parser`, deterministic: pypdf + the shared text
grammar), this adapter, a config row (`scraper.portal._DEFAULTS['file']`) and the shared
`portal_runner`. Its ads enter through `POST /listings/ingest/file`, which stores the PDF under
R2 `documents/<sha256>.pdf`, upserts its `documents` row and queues the sha256 on
`listing_detail_queue` (source='file'); the worker's drain reads the document, parses it,
stores its photos once and writes the ad through `listing_write.write_listings` like any other.

**The index is the `documents` table** (migration 782): one row per uploaded file, `ended_at`
set when the operator ends the offer (`POST /documents/{sha}/end`). So rule 3 runs verbatim:

  * `walk_category` lists the documents with `ended_at IS NULL` — every one a sighting, handed
    to `portal_runner.reconcile_sightings` like any walk's (rule 4: the operator still holds the
    document) — and reaches the end (one agenda-wide unit, the declared total its count);
  * its unit has no labels, so the runner's end of cycle nominates, at the verify priority, every
    active `file` ad no walk sighted since the cycle began: the ended documents. The index is a
    table of ours, so a walk that saw none measured an empty index (`index_is_ours`): its cycle
    still nominates, where a portal's empty walk proves nothing;
  * the drain's `fetch_detail` reads the document's row: ended or missing is the gone verdict,
    and the ordinary gone step (two verdicts at least the dwell apart) closes the ad 24-48 h
    after the operator ended it. A re-upload clears `ended_at` and re-queues the ad.

The page the drain stages (`portal_raw_pages`, page_kind 'detail') is the document's text as
the parser read it (`file_parser.ParsedDocument.staged`), so `scripts/reparse.py` re-derives a
listing from it without R2. The walk fits `jobs.RUNNER_WALK_TIMEOUT_S`, so it runs on the job
runner. Only the upload adds to the index and it arms the queue itself, so the worker's probe
skips the portal (`index_is_ours`); the Chrome extension never reaches a `file` ad.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from scraper import db, image_storage, portal_runner
from scraper.file_client import FileClient
from scraper.file_parser import parse_document
from scraper.portal import PortalConfig, deadline_reached
from scraper.portal_base import ListingGoneError
from scraper.portal_identity import FILE, document_url
from scraper.portal_runner import DrainItem
from scraper.rate_limit import RateLimiter

LOG = logging.getLogger(__name__)
SOURCE = FILE

_EMPTY_COUNTS = {"found_new": 0, "enqueued": 0}

_LIVE_DOCUMENTS_SQL = "SELECT sha256, storage_key FROM documents WHERE ended_at IS NULL ORDER BY sha256"
_DOCUMENT_SQL = "SELECT storage_key, filename, ended_at FROM documents WHERE sha256 = %s"


@dataclass(frozen=True)
class Document:
    storage_key: str
    filename: str
    ended_at: datetime | None


def read_document(conn: Any, sha256: str) -> Document:
    """The live document behind a `file` ad; ListingGoneError when it was ended or never held."""
    with conn.cursor() as cur:
        cur.execute(_DOCUMENT_SQL, (sha256,))
        row = cur.fetchone()
    if row is None or row[2] is not None:
        raise ListingGoneError(f"documents/{sha256}", None)
    return Document(storage_key=row[0], filename=row[1], ended_at=row[2])


class FilePortal(portal_runner.PortalDefaults):
    """Uploaded documents as a Portal: the documents table is the index, the row decides."""

    source = SOURCE
    walk_every_s = 6 * 3600
    walk_timeout_s = 15 * 60
    index_is_ours = True
    index_rate = 1.0

    def __init__(self, config: PortalConfig) -> None:
        self._categories = config.categories
        self.index_rate = config.limits.index_rate
        self.shared_rate_limiter = config.limits.shared_rate_limiter
        self.price_change_min_pct = config.limits.price_change_min_pct

    # --- index-walk seams (the documents table) ---
    def categories(self) -> list[dict[str, Any]]:
        return list(self._categories)

    def category_labels(self, category: dict[str, Any]) -> tuple[str | None, str | None]:
        return (None, None)

    def walk_category(
        self, category: dict[str, Any], conn: Any, dry_run: bool, limiter: RateLimiter,
        deadline: float | None = None,
    ) -> tuple[set[str], dict[str, int], int | None, int, bool]:
        # A deadline already spent is OUR stop and nominates nothing (rule 3); a dry run
        # reads nothing.
        if deadline_reached(deadline):
            return set(), dict(_EMPTY_COUNTS), None, 0, False
        if conn is None:
            return set(), dict(_EMPTY_COUNTS), 0, 0, True
        with conn.cursor() as cur:
            cur.execute(_LIVE_DOCUMENTS_SQL)
            rows = cur.fetchall()
        sightings = {sha: (storage_key, None) for sha, storage_key in rows}
        counts = portal_runner.reconcile_sightings(
            conn, SOURCE, sightings, min_change_pct=self.price_change_min_pct)
        return set(sightings), counts, len(sightings), 1, True

    def probe_category(
        self, category: dict[str, Any], conn: Any, dry_run: bool, limiter: RateLimiter,
        probe_pages: int,
    ) -> tuple[set[str], dict[str, int], int | None, int, bool]:
        # The worker never probes this portal (`index_is_ours`); a probe run by hand finds nothing.
        return set(), dict(_EMPTY_COUNTS), 0, 0, True

    # --- detail-drain seams ---
    def document(self, sha256: str) -> Document:
        with db.connect() as conn:
            return read_document(conn, sha256)

    def fetch_detail(self, client: FileClient, native_id: str, detail_ref: str | None) -> DrainItem:
        try:
            doc = self.document(native_id)
        except ListingGoneError:
            LOG.info("DETAIL id=%s: the document was ended or is not held: gone", native_id)
            return DrainItem(native_id=native_id, kind="gone")
        except Exception as exc:  # noqa: BLE001 - one listing must not kill the run
            return DrainItem(native_id=native_id, kind="error", error=str(exc))
        try:
            parsed = parse_document(
                client.fetch_document(doc.storage_key), sha256=native_id, filename=doc.filename,
                document_url=document_url(native_id), photo_url=image_storage.photo_url)
            for photo in parsed.photos:
                client.store_photo(photo.key, photo.data, photo.content_type)
        except Exception as exc:  # noqa: BLE001
            return DrainItem(native_id=native_id, kind="error", error=str(exc))
        return DrainItem(
            native_id=native_id, kind="ok",
            payload={"listing": parsed.listing, "html": parsed.staged, "status": 200,
                     "url": parsed.listing.source_url},
        )


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    portal_runner.configure_logging(args.verbose)

    config = portal_runner.load_config(SOURCE, args.dry_run)
    portal = FilePortal(config)

    workers = args.workers if args.workers is not None else config.limits.detail_workers
    rate = args.rate if args.rate is not None else config.limits.detail_rate
    max_detail = (
        args.max_detail if args.max_detail is not None
        else config.limits.max_detail_per_run
    )

    # Omitting both flags runs the walk then the drain in one job. In production the walk
    # runs on the job runner and the worker's drain lane reads the documents.
    rc = 0
    if not args.drain_only:
        rc = portal_runner.run_phase(
            portal, "index", portal_runner.run_index_walk, args.dry_run,
            max_seconds=args.max_seconds,
        )
    if rc == 0 and not args.index_only:
        rc = portal_runner.run_phase(
            portal, "detail", portal_runner.run_detail_drain, args.dry_run,
            max_claims=max_detail, detail_workers=workers, detail_rate=rate,
            max_seconds=args.max_seconds,
        )
    return rc


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="file: uploaded documents (portal framework)")
    p.add_argument(
        "--max-detail", type=int, default=None,
        help="cap detail-drain claims per run (omit = drain the queue)",
    )
    p.add_argument(
        "--workers", type=int, default=None,
        help="detail-fetch workers (default: per-portal config)",
    )
    p.add_argument(
        "--rate", type=float, default=None,
        help="detail-fetch requests/second ceiling (default: per-portal config)",
    )
    p.add_argument(
        "--max-seconds", type=float, default=None,
        help="wall-clock budget for EITHER phase; the phase stops and finalizes cleanly",
    )
    p.add_argument(
        "--index-only", action="store_true",
        help="walk the live documents and nominate the ended ones (no detail drain)",
    )
    p.add_argument(
        "--drain-only", action="store_true",
        help="drain the detail queue only (no walk)",
    )
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
