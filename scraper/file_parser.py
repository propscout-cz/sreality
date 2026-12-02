"""The eleventh portal's parser: an uploaded PDF -> ScrapedListing, and the photos it carries.

DETERMINISTIC, like the web parser: no LLM at ingest (Field-capture §3, R6/R7). The document's
text layer (`pypdf`) is read by the ONE text grammar the web parser uses
(`scraper.text_grammar.parse_text`):

  * **title** — the PDF's metadata title when it names the offer (an editor's file name or
    "Untitled" does not), else the first non-empty line, else the file name;
  * **description** — the whole text, whitespace tidied, at most MAX_DESCRIPTION characters;
  * **labelled facts** — a "Label: value" line (`text_grammar.split_fact`), a "Label<tab>value"
    line, and, for a label the grammar knows (`text_grammar.label_field`), a short "Label value"
    line or a label alone on its line with its value on the next one (a table's row as a PDF
    renderer lays it out), kept in `raw['facts']`;
  * the **categories** from the title, then the first line, then the file name;
  * the broker's **contacts** — a labelled or written phone / e-mail ->
    `raw['broker'] = {id: the email (lower) else the phone (+420…), name, email, phone, agency}`,
    and no broker block without an id (the web parser's shape; `toolkit.broker_sources`).

A PDF whose pages carry fewer than MIN_TEXT_CHARS non-blank characters has no text layer (a
scan): `has_text_layer` says so for the upload route, which refuses it before anything is
stored; this parser raises `NoTextLayer`.

**Photos** (ruling 1 of spec #2491, amended): every image embedded in the pages that the shared
byte sniff recognises (`media.is_image_bytes`; anything else Pillow decodes is re-encoded to
JPEG) and whose shorter side is at least `media.MIN_PHOTO_SIDE_PX` (logos, icons and QR codes
fall out), once per distinct bytes, in page order, at most MAX_IMAGES. Each is returned with its
bucket key (`image_storage.document_photo_key`) for the adapter to store, and its URL — the
open photo route the caller names (`photo_url`) — goes into `raw['image_urls']`, so the shared
image lane downloads, sniffs, hashes and stores it like any portal's photo.

The deterministic readings sit at the TOP LEVEL of `raw` (`title`, `description`, `price_czk`,
`area_m2`, `disposition`, `category_main`, `category_type`, `floor`, `total_floors`, `facts`,
`filename`, `sha256`, `image_urls`, `broker`): the field census reads `coalesce(raw->'params',
raw)`. `ParsedDocument.staged` is the text the listing was parsed from, as JSON: the drain
stages it as the ad's page and `parse_staged` re-derives the listing from it (scripts/reparse.py).
"""

from __future__ import annotations

import io
import json
import logging
import re
from collections.abc import Callable, Iterator
from itertools import islice
from dataclasses import dataclass
from typing import Any

from scraper import media
from scraper.hashing import file_sha256
from scraper.image_storage import document_photo_key, image_dimensions
from scraper.portal_identity import FILE
from scraper.scraped_listing import ScrapedListing
from scraper.text_grammar import (
    MAX_LABEL,
    MAX_VALUE,
    label_field,
    parse_text,
    split_fact,
    text_email,
)

LOG = logging.getLogger(__name__)

MAX_DESCRIPTION = 10_000
MAX_IMAGES = 40
# The drain runs inside the always-on worker, so one document's cost is bounded whatever its
# bytes claim: pages read, and embedded images DECODED (kept or not), one at a time.
MAX_PAGES = 200
MAX_IMAGES_EXAMINED = 400
MIN_TEXT_CHARS = 40
# A "Label value" line with no colon is read only when it is this short: a table row, not prose.
_MAX_ROW = 60
_MAX_LABEL_WORDS = 4
_MAX_TITLE = 200
_STAGED_VERSION = 1
_KEPT_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_SPACES = re.compile(r"[ \t   ]+")
_BLANKS = re.compile(r"\n{3,}")
# A metadata title an editor wrote for itself, not for the offer.
_EDITOR_TITLE = re.compile(
    r"^(?:untitled|bez\s+n[aá]zvu|microsoft\s+\w+\s*-.*|.*\.(?:docx?|pdf|odt|rtf|pages|indd|pptx?"
    r"|xlsx?|jpe?g|png))$", re.IGNORECASE)
_LETTER_START = re.compile(r"^[^\W\d_]")


class NoTextLayer(ValueError):
    """The PDF carries no text to read (a scan): refused at upload, never parsed."""


@dataclass(frozen=True)
class DocumentPhoto:
    key: str
    data: bytes
    content_type: str


@dataclass(frozen=True)
class ParsedDocument:
    listing: ScrapedListing
    photos: tuple[DocumentPhoto, ...]
    staged: str


def has_text_layer(data: bytes) -> bool:
    """At least MIN_TEXT_CHARS non-blank characters of text on the document's pages."""
    try:
        reader = _reader(data)
        seen = 0
        for page in islice(reader.pages, MAX_PAGES):
            seen += len(re.sub(r"\s", "", _page_text(page)))
            if seen >= MIN_TEXT_CHARS:
                return True
    except Exception as exc:  # noqa: BLE001 - an unreadable PDF has no text we can read
        LOG.info("PDF unreadable: %s", exc)
    return False


def _page_text(page: Any) -> str:
    try:
        return page.extract_text() or ""
    except Exception as exc:  # noqa: BLE001 - one unreadable page must not lose the document
        LOG.info("PDF page unreadable: %s", exc)
        return ""


def parse_document(data: bytes, *, sha256: str, filename: str, document_url: str,
                   photo_url: Callable[[str], str]) -> ParsedDocument:
    """One uploaded PDF. `sha256` is the ad's identity, `document_url` its stored source_url,
    `photo_url` turns a photo's bucket key into the URL the image lane downloads."""
    reader = _reader(data)
    pages = tuple(_page_text(page) for page in islice(reader.pages, MAX_PAGES))
    if len(re.sub(r"\s", "", "".join(pages))) < MIN_TEXT_CHARS:
        raise NoTextLayer(f"{sha256}: no text layer")
    meta = reader.metadata
    meta_title = _str(meta.title) if meta is not None else None
    photos = tuple(_photos(reader, sha256))
    staged = {
        "v": _STAGED_VERSION, "sha256": sha256, "filename": filename, "meta_title": meta_title,
        "pages": list(pages), "image_urls": [photo_url(p.key) for p in photos],
    }
    listing = _listing(staged, document_url)
    return ParsedDocument(listing, photos, json.dumps(staged, ensure_ascii=False, sort_keys=True))


def parse_staged(body: str, *, source_url: str) -> ScrapedListing:
    """The listing from the text the drain staged (`ParsedDocument.staged`): the re-parse
    seam's entry point, deterministic over the stored page."""
    return _listing(json.loads(body), source_url)


# --- the text ----------------------------------------------------------------------------------


def _reader(data: bytes) -> Any:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        reader.decrypt("")
    return reader


def _str(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def _lines(pages: list[str]) -> list[str]:
    return [line for page in pages for line in page.splitlines()]


def _description(pages: list[str]) -> str | None:
    lines = [_SPACES.sub(" ", line).strip() for line in _lines(pages)]
    text = _BLANKS.sub("\n\n", "\n".join(lines)).strip()
    return text[:MAX_DESCRIPTION].rstrip() or None


def _title(meta_title: str | None, first_line: str | None, filename: str) -> str | None:
    if meta_title and not _EDITOR_TITLE.match(meta_title):
        return meta_title[:_MAX_TITLE]
    if first_line:
        return first_line[:_MAX_TITLE]
    return _stem(filename)


def _stem(filename: str) -> str | None:
    stem = re.sub(r"\.pdf$", "", filename or "", flags=re.IGNORECASE)
    return _str(re.sub(r"[_\-]+", " ", stem))


def _fact(label: str, value: str) -> tuple[str, str] | None:
    label, value = label.strip(), _SPACES.sub(" ", value).strip()
    if (not label or not value or len(label) > MAX_LABEL or len(value) > MAX_VALUE
            or not _LETTER_START.match(label)):
        return None
    return label, value


def _known_prefix(line: str) -> tuple[str, str] | None:
    """A short row read "Label value" by its longest leading label the grammar knows."""
    words = line.split(" ")
    for n in range(min(_MAX_LABEL_WORDS, len(words) - 1), 0, -1):
        label = " ".join(words[:n])
        if label_field(label) is not None:
            return _fact(label, " ".join(words[n:]))
    return None


def _facts(pages: list[str]) -> list[tuple[str, str]]:
    lines = [line.strip() for line in _lines(pages)]
    lines = [line for line in lines if line]
    facts: list[tuple[str, str]] = []
    skip = False
    for i, line in enumerate(lines):
        if skip:
            skip = False
            continue
        tidy = _SPACES.sub(" ", line)
        fact = split_fact(tidy)
        if fact is None and "\t" in line:
            fact = _fact(*line.split("\t", 1))
        if fact is None and label_field(tidy) is not None and i + 1 < len(lines):
            following = _SPACES.sub(" ", lines[i + 1])
            if split_fact(following) is None and label_field(following) is None:
                fact = _fact(tidy, following)
                skip = fact is not None
        if fact is None and len(tidy) <= _MAX_ROW:
            fact = _known_prefix(tidy)
        if fact is not None:
            facts.append(fact)
    return facts


def _listing(staged: dict[str, Any], document_url: str) -> ScrapedListing:
    sha, filename = str(staged["sha256"]), str(staged.get("filename") or "")
    pages = [str(p) for p in staged.get("pages") or []]
    first_line = next((s for line in _lines(pages) if (s := _str(line))), None)
    title = _title(staged.get("meta_title"), first_line, filename)
    description = _description(pages)
    facts = _facts(pages)
    text = parse_text(title, description, facts, portal=FILE,
                      other_titles=(first_line, _stem(filename)))
    email = text.email or text_email(description)
    broker_id = email or text.phone
    image_urls = [str(u) for u in staged.get("image_urls") or []]
    raw: dict[str, Any] = {
        "title": title,
        "description": description,
        "price_czk": text.price_czk,
        "area_m2": text.area_m2,
        "disposition": text.disposition,
        "category_main": text.category_main,
        "category_type": text.category_type,
        "floor": text.floor,
        "total_floors": text.total_floors,
        "filename": filename,
        "sha256": sha,
        "image_urls": image_urls,
    }
    if facts:
        raw["facts"] = [[label, value] for label, value in facts]
    if broker_id is not None:
        raw["broker"] = {"id": broker_id, "name": None, "email": email, "phone": text.phone,
                         "agency": None}
    return ScrapedListing(
        source=FILE,
        source_id_native=sha,
        source_url=document_url,
        category_main=text.category_main,
        category_type=text.category_type,
        price_czk=text.price_czk,
        price_unit=text.price_unit,
        area_m2=text.area_m2,
        area_basis=text.area_basis,
        disposition=text.disposition,
        floor=text.floor,
        total_floors=text.total_floors,
        has_balcony=text.has_balcony,
        has_parking=text.has_parking,
        has_lift=text.has_lift,
        building_type=text.building_type,
        condition=text.condition,
        energy_rating=text.energy_rating,
        estate_area=text.estate_area,
        usable_area=text.usable_area,
        garden_area=text.garden_area,
        furnished=text.furnished,
        terrace=text.terrace,
        cellar=text.cellar,
        garage=text.garage,
        ownership=text.ownership,
        description=description,
        raw=raw,
    )


# --- the photos --------------------------------------------------------------------------------


def _photos(reader: Any, sha256: str) -> Iterator[DocumentPhoto]:
    seen: set[str] = set()
    n = 0
    examined = 0
    for page in islice(reader.pages, MAX_PAGES):
        try:
            keys = page.images.keys()
        except Exception as exc:  # noqa: BLE001 - one page's broken image list must not lose the ad
            LOG.info("PDF %s: a page's images are unreadable: %s", sha256, exc)
            continue
        for key in keys:
            examined += 1
            if examined > MAX_IMAGES_EXAMINED:
                LOG.info("PDF %s: stopped at %d embedded images", sha256, MAX_IMAGES_EXAMINED)
                return
            try:
                image = page.images[key]
            except Exception as exc:  # noqa: BLE001 - an image pypdf refuses (its size limits) is no photo
                LOG.info("PDF %s: image %s unreadable: %s", sha256, key, exc)
                continue
            photo = _photo_bytes(image)
            if photo is None:
                continue
            data, content_type = photo
            size = image_dimensions(data)
            digest = file_sha256(data)
            if (size is None or min(size) < media.MIN_PHOTO_SIDE_PX
                    or len(data) > media.MAX_IMAGE_BYTES or digest in seen):
                continue
            seen.add(digest)
            n += 1
            yield DocumentPhoto(document_photo_key(sha256, n), data, content_type)
            if n >= MAX_IMAGES:
                return


def _photo_bytes(image: Any) -> tuple[bytes, str] | None:
    """The image's own bytes when they are JPEG, PNG or WebP; anything else Pillow decodes,
    re-encoded to JPEG; None when neither works."""
    try:
        data = bytes(image.data)
        kind = media.is_image_bytes(data)
        if kind in _KEPT_TYPES:
            return data, kind
        out = io.BytesIO()
        image.image.convert("RGB").save(out, "JPEG", quality=90)
        return out.getvalue(), "image/jpeg"
    except Exception as exc:  # noqa: BLE001 - an image we cannot decode is no photo
        LOG.info("PDF image %s unreadable: %s", getattr(image, "name", "?"), exc)
        return None
