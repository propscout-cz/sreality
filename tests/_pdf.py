"""Tiny PDFs built in-test with pypdf alone: a text layer in a base-14 font (Czech letters through a
/Differences encoding, which pypdf's text extraction maps back), embedded JPEG photos and raw RGB
images. What the file portal's parser and the upload route read, with no fixture file to keep."""

from __future__ import annotations

import io

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    StreamObject,
)

# Czech letters cp1252 lacks, at byte codes 128+ through the font's /Differences.
_GLYPHS = {"č": "ccaron", "Č": "Ccaron", "š": "scaron", "Š": "Scaron", "ř": "rcaron", "Ř": "Rcaron",
           "ž": "zcaron", "Ž": "Zcaron", "ě": "ecaron", "Ě": "Ecaron", "ů": "uring", "ď": "dcaron",
           "ť": "tcaron", "ň": "ncaron"}
_CODES = {ch: 128 + i for i, ch in enumerate(_GLYPHS)}


def jpeg(width: int, height: int, color: tuple[int, int, int] = (120, 90, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, "JPEG")
    return buf.getvalue()


def _encoded(line: str) -> bytes:
    out = bytearray()
    for ch in line:
        out += bytes([_CODES[ch]]) if ch in _CODES else ch.encode("cp1252")
    return bytes(out).replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _image(writer: PdfWriter, width: int, height: int, data: bytes, jpeg_bytes: bool) -> object:
    stream = StreamObject() if jpeg_bytes else DecodedStreamObject()
    if jpeg_bytes:
        stream._data = data
        stream[NameObject("/Filter")] = NameObject("/DCTDecode")
    else:
        stream.set_data(data)
    stream.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
        NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    return writer._add_object(stream)


def pdf(lines: list[str], *, photos: list[bytes] = (), raw: list[tuple[int, int]] = (),
        title: str | None = None) -> bytes:
    """One A4 page: `lines` as text, each of `photos` (JPEG bytes) and each `raw` (width, height)
    solid RGB image drawn on it; `title` as the document's metadata title."""
    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/Encoding"): DictionaryObject({
            NameObject("/Type"): NameObject("/Encoding"),
            NameObject("/BaseEncoding"): NameObject("/WinAnsiEncoding"),
            NameObject("/Differences"): ArrayObject(
                [NumberObject(128)] + [NameObject(f"/{g}") for g in _GLYPHS.values()]),
        }),
    })
    ops = [b"BT /F1 11 Tf 14 TL 50 800 Td", *(b"(" + _encoded(line) + b") Tj T*" for line in lines), b"ET"]
    xobjects = DictionaryObject()
    images = [(Image.open(io.BytesIO(p)).size, p, True) for p in photos]
    images += [((w, h), bytes([200, 30, 30]) * (w * h), False) for w, h in raw]
    for i, ((w, h), data, is_jpeg) in enumerate(images, 1):
        xobjects[NameObject(f"/Im{i}")] = _image(writer, w, h, data, is_jpeg)
        ops.append(f"q {w} 0 0 {h} 40 {40 + i} cm /Im{i} Do Q".encode())
    content = DecodedStreamObject()
    content.set_data(b"\n".join(ops))
    page[NameObject("/Contents")] = writer._add_object(content)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        NameObject("/XObject"): xobjects,
    })
    if title is not None:
        writer.add_metadata({"/Title": title})
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


EXPOSE = [
    "Prodej bytu 2+kk, Praha 6 - Dejvice",
    "Cena: 5 990 000 Kč",
    "Užitná plocha:\t54 m²",
    "Podlaží: 3. NP",
    "Vlastnictví osobní",
    "Stav",
    "velmi dobrý",
    "Kontakt: jan.novak@rk-novak.cz, +420 602 123 456",
    "Prodáváme světlý byt ve třetím patře cihlového domu s balkonem a sklepem, ulice Šárecká.",
]


def expose() -> bytes:
    """A text-layer exposé: two photos at least 200 px a side (one embedded twice) and a 16 px icon."""
    return pdf(EXPOSE, photos=[jpeg(640, 480), jpeg(300, 400, (10, 200, 10)), jpeg(640, 480)],
               raw=[(16, 16)], title="Exposé")


def scan() -> bytes:
    """An image-only "scan": one page-size photo and no text."""
    return pdf([], photos=[jpeg(800, 1100, (230, 230, 230))])
