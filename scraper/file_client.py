"""Storage for the eleventh portal, `file` (an uploaded document): read and store only.

The documents the operator uploads live in R2 under the private `documents/` prefix
(api/ingest.py writes them); the photos the parser finds in one are stored once under
`doc/<sha256>/<n>.jpg`, which the open photo route serves (image_storage.LISTING_PHOTO_KEY_RE).
One R2 client per process, the image lane's (`image_storage.R2Client.from_env`). No egress,
no proxy and no pacing: nothing here talks to a portal. The drain's limiter is still acquired
per document, so a run past its deadline is refused like any portal's.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from scraper import image_storage

if TYPE_CHECKING:
    from scraper.rate_limit import RateLimiter

_R2: image_storage.R2Client | None = None
_R2_LOCK = threading.Lock()


def _store() -> image_storage.R2Client:
    global _R2
    if _R2 is None:
        with _R2_LOCK:
            if _R2 is None:
                # Bounded: the drain holds the shared pass lock around this client's calls.
                _R2 = image_storage.R2Client.from_env(connect_timeout_s=5, read_timeout_s=30, max_attempts=2)
    return _R2


class FileClient:
    """One document's bytes by its storage key; one photo's bytes stored under its key."""

    def __init__(self, *, limiter: "RateLimiter | None" = None,
                 store: image_storage.R2Client | None = None) -> None:
        self._limiter = limiter
        self._r2 = store

    def _bucket(self) -> image_storage.R2Client:
        return self._r2 if self._r2 is not None else _store()

    def fetch_document(self, storage_key: str) -> bytes:
        if self._limiter is not None:
            self._limiter.acquire()
        return self._bucket().download_bytes(storage_key)

    def store_photo(self, key: str, data: bytes, content_type: str) -> None:
        if not image_storage.LISTING_PHOTO_KEY_RE.match(key):
            raise ValueError(f"not a photo key: {key!r}")
        self._bucket().upload_bytes(key, data, content_type=content_type)
