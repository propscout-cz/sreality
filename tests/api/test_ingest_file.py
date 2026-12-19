"""POST /listings/ingest/file, GET /documents/{sha}, POST /documents/{sha}/end — an uploaded PDF is the
eleventh portal's ad (api/ingest.py, spec #2491).

The same stateful fake as tests/api/test_ingest.py (the three tables the link route touches, behind the
REAL `scraper.db` readers and writers) plus the `documents` table and an R2 stub that records every put,
so each test drives the route as the drain would see it. Callers are real JWTs (the conftest's JWKS stub)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pypdf")
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from api import attachments  # noqa: E402
from api import dependencies as deps  # noqa: E402
from api import main as api_main  # noqa: E402
from scraper import db  # noqa: E402
from scraper.hashing import file_sha256  # noqa: E402
from tests._pdf import expose, scan  # noqa: E402
from tests.api._jwt import mint  # noqa: E402
from tests.api.test_ingest import KEYS, _Conn, _Cur, _Store  # noqa: E402

PDF = expose()
SHA = file_sha256(PDF)
ACCOUNT = "00000000-0000-0000-0000-0000000000aa"
ENDED = datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)
NO_TEXT = "PDF nemá textovou vrstvu, zatím ho neumíme přečíst."
NOT_PDF = "Soubor není PDF."


class _DocStore(_Store):
    def __init__(self) -> None:
        super().__init__()
        self.documents: dict[str, dict[str, Any]] = {}


class _DocCur(_Cur):
    def execute(self, sql: str, params: Any = None) -> None:
        text = " ".join(sql.split())
        s = self.s
        if text.startswith("SELECT m.account_id FROM account_members"):
            self._rows, self.rowcount = [(ACCOUNT,)], 1
        elif text.startswith("INSERT INTO documents"):
            sha, key, filename, mime, size, account = params
            s.writes.append("document")
            row = s.documents.get(sha)
            if row is None:
                s.documents[sha] = {"storage_key": key, "filename": filename, "mime_type": mime,
                                    "byte_size": size, "uploaded_by_account_id": account, "ended_at": None}
            else:
                row.update(ended_at=None, filename=filename)
            self._rows, self.rowcount = [], 1
        elif text.startswith("SELECT storage_key, filename FROM documents"):
            row = s.documents.get(params[0])
            self._rows = [(row["storage_key"], row["filename"])] if row else []
        elif text.startswith("UPDATE documents SET ended_at = coalesce(ended_at, now())"):
            row = s.documents.get(params[0])
            if row is not None and row["ended_at"] is None:
                row["ended_at"] = ENDED
            self._rows = [(params[0], row["ended_at"])] if row else []
        else:
            super().execute(sql, params)


class _DocConn(_Conn):
    def cursor(self) -> _DocCur:
        return _DocCur(self.store)


class _Bucket:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts: list[tuple[str, str]] = []

    def upload_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> None:
        self.puts.append((key, content_type))
        self.objects[key] = data

    def download_bytes(self, key: str) -> bytes:
        return self.objects[key]


def _jwt(admin: bool) -> dict[str, str]:
    claims = {"sub": "op", "app_metadata": {"is_admin": True}} if admin else {"sub": "u"}
    return {"Authorization": f"Bearer {mint(claims)}"}


@pytest.fixture()
def store() -> _DocStore:
    return _DocStore()


@pytest.fixture()
def bucket(monkeypatch) -> _Bucket:
    stub = _Bucket()
    monkeypatch.setattr(attachments, "storage", lambda: stub)
    return stub


@pytest.fixture()
def client(store: _DocStore, bucket: _Bucket, monkeypatch: pytest.MonkeyPatch):
    # The suite runs under the local-dev opt-out (tests/conftest.py); these gates are production's.
    monkeypatch.delenv("API_AUTH_OPTIONAL", raising=False)
    api_main.app.dependency_overrides[deps.get_db_conn] = lambda: _DocConn(store)
    yield TestClient(api_main.app)
    api_main.app.dependency_overrides.clear()


def _upload(client: Any, data: bytes = PDF, name: str = "Nabídka bytu.pdf", admin: bool = True) -> Any:
    return client.post("/listings/ingest/file", files={"file": (name, data, "application/pdf")},
                       headers=_jwt(admin))


def _state(client: Any, **kw: Any) -> dict[str, Any]:
    res = _upload(client, **kw)
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == KEYS
    return body


# --- the upload --------------------------------------------------------------------------------


def test_a_text_layer_pdf_is_stored_indexed_and_queued_then_held_once_drained(client, store, bucket) -> None:
    body = _state(client)
    assert body["state"] == "queued" and body["message_cs"] is None
    assert (body["source"], body["source_id_native"]) == ("file", SHA)
    assert bucket.puts == [(f"documents/{SHA}.pdf", "application/pdf")] and bucket.objects[f"documents/{SHA}.pdf"] == PDF
    doc = store.documents[SHA]
    assert doc == {"storage_key": f"documents/{SHA}.pdf", "filename": "Nabídka bytu.pdf",
                   "mime_type": "application/pdf", "byte_size": len(PDF),
                   "uploaded_by_account_id": ACCOUNT, "ended_at": None}
    q = store.queue[("file", SHA)]
    assert q["priority"] == db.QUEUE_PRIORITY_NEW and q["detail_ref"] == f"documents/{SHA}.pdf"
    # The drain writes the ad and deletes the row: the dialog's poll reads `held`.
    store.listings[("file", SHA)] = (77, True, 88)
    del store.queue[("file", SHA)]
    res = client.get(f"/listings/ingest/file/{SHA}", headers=_jwt(True))
    assert res.status_code == 200 and res.json()["state"] == "held" and res.json()["property_id"] == 88


def test_the_same_bytes_again_are_the_same_ad_and_queue_nothing(client, store, bucket) -> None:
    store.listings[("file", SHA)] = (77, True, 88)
    store.documents[SHA] = {"storage_key": f"documents/{SHA}.pdf", "filename": "old.pdf",
                            "mime_type": "application/pdf", "byte_size": len(PDF),
                            "uploaded_by_account_id": None, "ended_at": ENDED}
    body = _state(client)
    assert body["state"] == "held" and (body["listing_id"], body["property_id"]) == (77, 88)
    assert store.documents[SHA]["ended_at"] is None and store.documents[SHA]["filename"] == "Nabídka bytu.pdf"
    assert store.queue == {} and "enqueue" not in store.writes


def test_a_closed_ad_uploaded_again_is_re_armed(client, store) -> None:
    store.listings[("file", SHA)] = (77, False, 88)
    body = _state(client)
    assert body["state"] == "held" and body["is_active"] is False
    assert store.queue[("file", SHA)]["priority"] == db.QUEUE_PRIORITY_NEW


def test_a_scan_is_refused_and_nothing_is_stored(client, store, bucket) -> None:
    body = _state(client, data=scan())
    assert body["state"] == "refused" and body["message_cs"] == NO_TEXT
    assert body["source"] is None and body["queue"] is None
    assert bucket.puts == [] and store.documents == {} and store.writes == []


@pytest.mark.parametrize("data, name", [
    (b"Prodej bytu 2+kk, cena 5 990 000 Kc", "nabidka.txt"),   # not an allowed type at all
    (b"<html>a page saved as .pdf</html>", "nabidka.pdf"),      # a PDF by name, not by its bytes
])
def test_a_non_pdf_is_refused_and_nothing_is_stored(client, store, bucket, data: bytes, name: str) -> None:
    body = _state(client, data=data, name=name)
    assert body["state"] == "refused" and body["message_cs"] == NOT_PDF
    assert bucket.puts == [] and store.documents == {} and store.writes == []


def test_the_upload_is_admin_only(client, store, bucket) -> None:
    assert _upload(client, admin=False).status_code == 403
    assert client.post("/listings/ingest/file", files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 401
    assert bucket.puts == [] and store.documents == {}


# --- the document ------------------------------------------------------------------------------


def test_any_signed_in_user_downloads_the_document(client, store, bucket) -> None:
    _state(client)
    res = client.get(f"/documents/{SHA}", headers=_jwt(False))
    assert res.status_code == 200 and res.content == PDF
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("attachment;")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "private" in res.headers["cache-control"]


def test_the_document_needs_a_jwt_and_an_unknown_one_is_404(client, store, bucket) -> None:
    _state(client)
    assert client.get(f"/documents/{SHA}").status_code == 401
    assert client.get(f"/documents/{'c' * 64}", headers=_jwt(False)).status_code == 404
    assert client.get("/documents/not-a-sha", headers=_jwt(False)).status_code == 404


def test_ending_a_document_is_admin_only_and_stamps_once(client, store) -> None:
    _state(client)
    assert client.post(f"/documents/{SHA}/end", headers=_jwt(False)).status_code == 403
    assert client.post(f"/documents/{SHA}/end").status_code == 401
    res = client.post(f"/documents/{SHA}/end", headers=_jwt(True))
    assert res.status_code == 200 and res.json()["sha256"] == SHA
    assert datetime.fromisoformat(res.json()["ended_at"]) == ENDED == store.documents[SHA]["ended_at"]
    assert client.post(f"/documents/{SHA}/end", headers=_jwt(True)).json()["ended_at"] == res.json()["ended_at"]
    assert store.listings == {}   # nothing touches listings: the walk and the gone step close the ad
    assert client.post(f"/documents/{'c' * 64}/end", headers=_jwt(True)).status_code == 404
    # A re-upload reopens it.
    _state(client)
    assert store.documents[SHA]["ended_at"] is None
