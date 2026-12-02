"""POST /listings/ingest + GET /listings/ingest/{source}/{native_id}: a pasted ad link → ONE
ingest state (docs/design/new-property-from-link.md §3.2). The route never fetches a page: it
resolves the link (`scraper.portal_identity`), answers from what we hold, and otherwise hands the
ad to the worker's drain through the same `listing_detail_queue` row a walk would write. Market
data only, on the service-role connection: no per-account field ever rides along.

POST /listings/ingest/file is the same answer for an uploaded PDF (spec #2491): the eleventh
portal, `file`, keyed on the file's sha256. A PDF with no text layer, or no PDF at all, is refused
before anything is stored; else the bytes go to R2 under the private `documents/` prefix, the
`documents` row (the portal's index) is upserted — a re-upload clears `ended_at` — and the ad is
armed exactly as a link's. GET /documents/{sha} serves the bytes to any signed-in user (the ad's
page), POST /documents/{sha}/end stamps `ended_at`: the next walk no longer sees the document and
the drain's gone step closes the ad (rule 3); nothing here touches `listings`."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, Response, UploadFile

from api import attachments, tenant_pool
from scraper import db
from scraper.file_parser import has_text_layer
from scraper.portal_identity import (
    FILE,
    MAX_URL_LENGTH,
    SOURCES,
    TOO_LONG_CS,
    UNKNOWN_HOST_CS,
    Refused,
    resolve_url,
)

GONE_CS = "Inzerát na portálu už není."
FAILED_CS = "Stránku se nepodařilo načíst, zkuste to později."
NOT_LANDED_CS = "Tento inzerát neumíme přidat."
NOT_PDF_CS = "Soubor není PDF."
NO_TEXT_CS = "PDF nemá textovou vrstvu, zatím ho neumíme přečíst."
PDF_MIME = "application/pdf"
# A PDF's header sits in its first 1024 bytes (ISO 32000-1 §7.5.2).
_PDF_HEADER = b"%PDF-"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_UPSERT_DOCUMENT_SQL = """
    INSERT INTO documents (sha256, storage_key, filename, mime_type, byte_size, uploaded_by_account_id)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (sha256) DO UPDATE SET ended_at = NULL, filename = EXCLUDED.filename
"""
_DOCUMENT_SQL = "SELECT storage_key, filename FROM documents WHERE sha256 = %s"
_END_DOCUMENT_SQL = """
    UPDATE documents SET ended_at = coalesce(ended_at, now())
    WHERE sha256 = %s
    RETURNING sha256, ended_at
"""


def ingest_link(conn: Any, text: str) -> dict[str, Any]:
    """POST: resolve the first link in `text`; hand an ad we do not hold (or hold inactive)
    to the drain. Idempotent: a live queue row only gains acquisition priority."""
    resolved = resolve_url(text)
    if isinstance(resolved, Refused):
        return _state("refused", message_cs=resolved.message_cs)
    source, native = resolved.source, resolved.native_id
    queue = db.queue_state(conn, source, native)
    held = _held(conn, source, native)
    if held is not None:
        if not held["is_active"]:
            # The walk's stored URL, not the paste: a paste never re-aims a held ad's fetch.
            ref = held["source_url"] or resolved.detail_ref
            queue = _arm(conn, source, native, ref, queue)
        return _state("held", source=source, native=native, held=held, queue=queue)
    if queue is None and db.latest_completion_outcome(conn, source, native) == "gone":
        return _state("gone", source=source, native=native, message_cs=GONE_CS)
    queue = _arm(conn, source, native, resolved.detail_ref, queue)
    return _state("queued", source=source, native=native, queue=queue)


def document_key(sha256: str) -> str:
    """The private R2 key of an uploaded document (never a photo key: LISTING_PHOTO_KEY_RE)."""
    return f"documents/{sha256}.pdf"


def ingest_file(conn: Any, file: UploadFile, claims: dict[str, Any]) -> dict[str, Any]:
    """POST: one uploaded PDF → the same ingest state a pasted link gets. Idempotent: the same
    bytes are the same ad, held once written."""
    try:
        upload = attachments.read_upload(file, allowed=frozenset({PDF_MIME}))
    except HTTPException as exc:
        if exc.status_code == 415:
            return _state("refused", message_cs=NOT_PDF_CS)
        raise
    if _PDF_HEADER not in upload.data[:1024]:
        return _state("refused", message_cs=NOT_PDF_CS)
    if not has_text_layer(upload.data):
        return _state("refused", message_cs=NO_TEXT_CS)
    sha, key = upload.sha256, document_key(upload.sha256)
    # The bytes before the row, so the index never names an object the bucket lacks.
    attachments.storage().upload_bytes(key, upload.data, content_type=PDF_MIME)
    with conn.cursor() as cur:
        cur.execute(_UPSERT_DOCUMENT_SQL, (sha, key, upload.filename, PDF_MIME, len(upload.data),
                                           tenant_pool.resolve_account_id(conn, claims)))
    queue = db.queue_state(conn, FILE, sha)
    held = _held(conn, FILE, sha)
    if held is not None:
        if not held["is_active"]:
            queue = _arm(conn, FILE, sha, key, queue)
        return _state("held", source=FILE, native=sha, held=held, queue=queue)
    queue = _arm(conn, FILE, sha, key, queue)
    return _state("queued", source=FILE, native=sha, queue=queue)


def document_response(conn: Any, sha256: str) -> Response:
    """GET /documents/{sha}: the PDF, as a download, to any signed-in caller (ruling 2)."""
    row = _document(conn, sha256)
    data = attachments.storage().download_bytes(row[0])
    return attachments.file_response(data, PDF_MIME, row[1])


def end_document(conn: Any, sha256: str) -> dict[str, Any]:
    """POST /documents/{sha}/end: the operator ended the offer; the first stamp stays."""
    if not _SHA256_RE.match(sha256):
        raise HTTPException(404, "no such document")
    with conn.cursor() as cur:
        cur.execute(_END_DOCUMENT_SQL, (sha256,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "no such document")
    return {"sha256": row[0], "ended_at": row[1]}


def _document(conn: Any, sha256: str) -> tuple[str, str]:
    if not _SHA256_RE.match(sha256):
        raise HTTPException(404, "no such document")
    with conn.cursor() as cur:
        cur.execute(_DOCUMENT_SQL, (sha256,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "no such document")
    return row[0], row[1]


def ingest_state(conn: Any, source: str, native: str) -> dict[str, Any]:
    """GET: the same state, read-only — what a dialog polls while the drain works."""
    if source not in SOURCES:
        return _state("refused", message_cs=UNKNOWN_HOST_CS)
    if len(native) > MAX_URL_LENGTH:
        return _state("refused", message_cs=TOO_LONG_CS)
    # Queue first, listing second: the drain commits the listing BEFORE it deletes the
    # row, so a row already gone here means its listing is visible to the next read.
    queue = db.queue_state(conn, source, native)
    held = _held(conn, source, native)
    if held is not None:
        return _state("held", source=source, native=native, held=held, queue=queue)
    if queue is not None:
        if queue["given_up"]:
            return _state("failed", source=source, native=native, queue=queue, message_cs=FAILED_CS)
        return _state("queued", source=source, native=native, queue=queue)
    if db.latest_completion_outcome(conn, source, native) == "gone":
        return _state("gone", source=source, native=native, message_cs=GONE_CS)
    # Nothing queued, nothing held, no gone verdict: the drain read a page it could not
    # land (a category we do not write), or nothing was ever asked. Terminal, so no dialog
    # polls forever, and not "try later": a re-paste ends here again.
    return _state("failed", source=source, native=native, message_cs=NOT_LANDED_CS)


def _arm(
    conn: Any, source: str, native: str, detail_ref: str, queue: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if queue is not None and not queue["given_up"]:
        if queue["claimed_at"] is None:
            db.raise_unclaimed_priority(conn, source, [native], db.QUEUE_PRIORITY_NEW)
        return queue
    db.enqueue_detail(
        conn, source, [(native, db.detail_ref(source, detail_ref), None, db.QUEUE_PRIORITY_NEW)],
    )
    if queue is not None:
        db.rearm_given_up(conn, source, [native])
    return db.queue_state(conn, source, native)


def _held(conn: Any, source: str, native: str) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, is_active, property_id, source_url FROM listings "
            "WHERE source = %s AND source_id_native = %s",
            (source, native),
        )
        row = cur.fetchone()
    if row is None:
        return None
    listing_id, is_active, property_id, source_url = row
    return {"listing_id": listing_id, "is_active": bool(is_active), "property_id": property_id,
            "source_url": source_url}


def _state(
    state: str,
    *,
    source: str | None = None,
    native: str | None = None,
    held: dict[str, Any] | None = None,
    queue: dict[str, Any] | None = None,
    message_cs: str | None = None,
) -> dict[str, Any]:
    return {
        "state": state,
        "message_cs": message_cs,
        "source": source,
        "source_id_native": native,
        "listing_id": held["listing_id"] if held else None,
        "is_active": held["is_active"] if held else None,
        "property_id": held["property_id"] if held else None,
        "queue": queue,
    }
