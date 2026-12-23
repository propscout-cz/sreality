"""The eleventh portal's parser (scraper/file_parser.py): a PDF's text through the ONE text grammar,
its photos once each under the open photo route, and a scan refused. PDFs are built in-test (tests/_pdf.py)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("pypdf")

from scraper import file_parser  # noqa: E402
from scraper.file_parser import NoTextLayer, has_text_layer, parse_document, parse_staged  # noqa: E402
from scraper.image_storage import LISTING_PHOTO_KEY_RE, photo_url  # noqa: E402
from tests._pdf import EXPOSE, expose, jpeg, pdf, scan  # noqa: E402

SHA = "ab" * 32
URL = f"https://app.propscout.cz/dokument/{SHA}"


def _parse(data: bytes, filename: str = "nabidka.pdf") -> file_parser.ParsedDocument:
    return parse_document(data, sha256=SHA, filename=filename, document_url=URL, photo_url=photo_url)


def test_the_text_reads_through_the_shared_grammar() -> None:
    listing = _parse(expose()).listing
    assert (listing.source, listing.source_id_native, listing.source_url) == ("file", SHA, URL)
    assert (listing.category_main, listing.category_type) == ("byt", "prodej")
    assert listing.price_czk == 5_990_000 and listing.price_unit == "za nemovitost"
    assert listing.area_m2 == 54.0 and listing.disposition == "2+kk"
    assert listing.ownership == "osobni" and listing.condition == "velmi_dobry"
    assert listing.floor is not None
    assert "Šárecká" in listing.description
    raw = listing.raw
    assert raw["broker"] == {"id": "jan.novak@rk-novak.cz", "name": None, "email": "jan.novak@rk-novak.cz",
                             "phone": "+420602123456", "agency": None}
    # "Label: value", "Label<tab>value", a known label beside its value and a label above its value.
    assert ["Cena", "5 990 000 Kč"] in raw["facts"] and ["Užitná plocha", "54 m²"] in raw["facts"]
    assert ["Vlastnictví", "osobní"] in raw["facts"] and ["Stav", "velmi dobrý"] in raw["facts"]
    assert raw["filename"] == "nabidka.pdf" and raw["sha256"] == SHA


def test_the_title_is_the_metadata_title_then_the_first_line_then_the_file_name() -> None:
    assert _parse(expose()).listing.raw["title"] == "Exposé"
    assert _parse(pdf(EXPOSE, title="Microsoft Word - nabidka.docx")).listing.raw["title"] == EXPOSE[0]
    assert _parse(pdf(EXPOSE)).listing.raw["title"] == EXPOSE[0]
    assert file_parser._title(None, None, "prodej-domu_Brno.PDF") == "prodej domu Brno"


def test_the_photos_are_stored_once_each_under_the_open_photo_route_and_the_icon_is_skipped() -> None:
    parsed = _parse(expose())
    keys = [p.key for p in parsed.photos]
    assert keys == [f"doc/{SHA}/1.jpg", f"doc/{SHA}/2.jpg"]   # the repeated photo once, the icon never
    assert all(LISTING_PHOTO_KEY_RE.match(k) for k in keys)
    assert [p.content_type for p in parsed.photos] == ["image/jpeg", "image/jpeg"]
    assert parsed.listing.raw["image_urls"] == [
        f"https://api.propscout.cz/images/doc/{SHA}/1.jpg", f"https://api.propscout.cz/images/doc/{SHA}/2.jpg"]


def test_a_png_photo_keeps_its_bytes_and_type() -> None:
    parsed = _parse(pdf(EXPOSE, raw=[(240, 320)]))
    assert [(p.key, p.content_type) for p in parsed.photos] == [(f"doc/{SHA}/1.jpg", "image/png")]
    assert parsed.photos[0].data[:8] == b"\x89PNG\r\n\x1a\n"


def test_a_scan_has_no_text_layer_and_is_never_parsed() -> None:
    assert has_text_layer(expose()) is True
    assert has_text_layer(scan()) is False
    assert has_text_layer(b"%PDF-1.4 not really") is False
    assert has_text_layer(b"plain text, no PDF") is False
    with pytest.raises(NoTextLayer):
        _parse(scan())
    # A line or two is no text layer either (a scan's page number, a stamp).
    assert has_text_layer(pdf(["Strana 1"], photos=[jpeg(800, 1100)])) is False


def test_the_staged_text_re_derives_the_same_listing() -> None:
    parsed = _parse(expose())
    staged = json.loads(parsed.staged)
    assert staged["sha256"] == SHA and staged["meta_title"] == "Exposé"
    assert staged["image_urls"] == parsed.listing.raw["image_urls"]
    assert parse_staged(parsed.staged, source_url=URL) == parsed.listing


def test_the_description_is_capped_and_tidy() -> None:
    long = ["Prodej domu v Brně", *(f"Řádek {i}:   " + "slovo " * 30 for i in range(80))]
    description = _parse(pdf(long)).listing.description
    assert len(description) <= file_parser.MAX_DESCRIPTION
    assert "   " not in description


def test_a_document_photo_url_is_an_ordinary_photo_url_for_the_image_lane(monkeypatch) -> None:
    """The shared image lane takes the URL as it takes any portal's: egress admits it, the sreality
    transform leaves it alone, and the bytes are stored under the ad's own `img/<listing>/<image>.jpg`."""
    from scraper import egress, image_storage
    from scraper import main as image_lane

    url = _parse(expose()).listing.raw["image_urls"][0]
    egress.check_url(url)
    assert image_storage.with_transform(url) == url
    assert image_storage.rendition_for(url) == image_storage.RENDITION_NATIVE
    photo = jpeg(640, 480)
    monkeypatch.setattr(image_storage, "download_image", lambda u, proxies=None: photo)
    monkeypatch.setattr(image_lane, "_pace_host", lambda host: None)
    puts: list[tuple[str, str]] = []

    class _R2:
        def upload_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> None:
            puts.append((key, content_type))

    key, _phash, rendition, size, error = image_lane._fetch_one_image(41, 7, url, _R2())
    assert error is None and key == "img/41/7.jpg" and puts == [("img/41/7.jpg", "image/jpeg")]
    assert (rendition, size) == (image_storage.RENDITION_NATIVE, (640, 480))


def test_three_embedded_photos_are_three_urls_and_the_icon_under_the_floor_is_not() -> None:
    photos = [jpeg(640, 480, (200, 10, 10)), jpeg(800, 600, (10, 200, 10)), jpeg(480, 640, (10, 10, 200)),
              jpeg(199, 400)]
    parsed = _parse(pdf(EXPOSE, photos=photos, raw=[(16, 16)]))
    assert parsed.listing.raw["image_urls"] == [
        f"https://api.propscout.cz/images/doc/{SHA}/{n}.jpg" for n in (1, 2, 3)]
    assert [p.key for p in parsed.photos] == [f"doc/{SHA}/{n}.jpg" for n in (1, 2, 3)]


def test_a_document_stops_decoding_at_the_examined_cap_whatever_it_holds(monkeypatch) -> None:
    """The drain runs in the always-on worker: images are decoded one at a time and only up to
    MAX_IMAGES_EXAMINED, kept or not, so a document of many small images costs a bounded amount."""
    monkeypatch.setattr(file_parser, "MAX_IMAGES_EXAMINED", 2)
    photos = [jpeg(400, 300, (10 * i, 20, 30)) for i in range(1, 5)]
    parsed = _parse(pdf(EXPOSE, photos=photos))
    assert [p.key for p in parsed.photos] == [f"doc/{SHA}/1.jpg", f"doc/{SHA}/2.jpg"]


def test_an_image_the_reader_refuses_is_skipped_and_the_rest_are_kept(monkeypatch) -> None:
    import io

    from pypdf import PdfReader

    images_cls = type(PdfReader(io.BytesIO(expose())).pages[0].images)
    real = images_cls.__getitem__
    calls = {"n": 0}

    def getitem(self: object, index: object) -> object:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("stream decompresses past the limit")
        return real(self, index)

    monkeypatch.setattr(images_cls, "__getitem__", getitem)
    parsed = _parse(pdf(EXPOSE, photos=[jpeg(400, 300, (1, 2, 3)), jpeg(400, 300, (9, 8, 7))]))
    assert len(parsed.photos) == 1


def test_a_page_whose_text_cannot_be_read_does_not_lose_the_document(monkeypatch) -> None:
    from pypdf import PageObject

    real = PageObject.extract_text
    calls = {"n": 0}

    def extract(self: object, *args: object, **kwargs: object) -> str:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("broken content stream")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(PageObject, "extract_text", extract)
    assert file_parser._page_text(type("P", (), {"extract_text": lambda self: 1 / 0})()) == ""
    assert _parse(expose()).listing.source == "file"
