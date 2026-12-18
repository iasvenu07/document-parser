"""Public synchronous parser. The API and folder command use this same pipeline."""

from __future__ import annotations

from pathlib import Path
from threading import RLock

from PIL import Image

from .core import MAX_BYTES, Builder, ParseError, Raster, limit
from .figures import decode_image
from .layout import finish
from .pdf import parse_pdf
from .processing import Engines, Processor
from .schema import Document, Format, Page
from .word import parse_docx

EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}
# PDFium must not be used by multiple threads at once, even on different documents.
_lock = RLock()


def identify(data: bytes, name: str) -> Format:
    limit(len(data) > MAX_BYTES, "25 MiB input")
    if not data:
        raise ParseError("empty_file", "The file is empty.")
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if (
            "EncryptedPackage".encode("utf-16le") in data
            or "EncryptionInfo".encode("utf-16le") in data
        ):
            raise ParseError("encrypted_file", "Remove Office encryption before parsing.")
        raise ParseError(
            "unsupported_format", "Legacy Office files are unsupported. Export as DOCX.", 415
        )
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"PK"):
        return "docx"
    if data[:1024].lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"%PDF-"):
        return "pdf"
    if Path(name).suffix.lower() in EXTENSIONS:
        raise ParseError("invalid_header", "The file header does not match a supported document.")
    raise ParseError("unsupported_format", "Expected PDF, DOCX, PNG or JPEG.", 415)


class Parser:
    def __init__(self, engines: Engines | None = None):
        self.engines = engines or Engines()

    def parse(self, data: bytes, filename: str = "") -> Document:
        fmt = identify(data, filename)
        builder = Builder(fmt)
        proc = Processor(self.engines, builder)
        with _lock:
            try:
                if fmt == "pdf":
                    parse_pdf(data, proc)
                elif fmt == "docx":
                    parse_docx(data, proc)
                else:
                    try:
                        image = decode_image(data, builder, (fmt.upper(),))
                    except (OSError, ValueError, SyntaxError) as exc:
                        raise ParseError("malformed_image", "Cannot decode this image.") from exc
                    page = Page(number=1, width=image.width, height=image.height, unit="px")
                    builder.add_page(page)
                    builder.extend(proc.page(page, Raster(image, (0, 0, *image.size))))
            except Image.DecompressionBombError as exc:
                raise ParseError("limit_exceeded", "Image exceeds safe pixel limits.", 413) from exc
        return finish(builder.doc)
