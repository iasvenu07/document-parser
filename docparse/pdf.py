"""PDFium rendering and pdfplumber analysis use the same visible crop rectangle."""

from __future__ import annotations

import math
from contextlib import closing
from functools import partial
from io import BytesIO

import pdfplumber
import pypdfium2 as pdfium
from pdfminer.pdfdocument import PDFPasswordIncorrect

from .core import MAX_PAGES, ParseError, Raster, area, intersect, limit
from .processing import Processor
from .schema import Page


def _render(view, builder):
    w, h = view.get_size()
    if not (0 < w <= 14400 and 0 < h <= 14400):
        raise ParseError("malformed_pdf", "PDF has invalid page dimensions.")
    scale = min(3, 3200 / max(w, h))
    builder.charge_pixels(math.ceil(w * scale) * math.ceil(h * scale))
    with closing(view.render(scale=scale)) as bitmap:
        return bitmap.to_pil().convert("RGB")


def parse_pdf(data: bytes, proc: Processor):
    if b"%%EOF" not in data[-4096:]:
        raise ParseError("malformed_pdf", "PDF end marker is missing.")
    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            if pdf.doc.encryption:
                raise ParseError("encrypted_file", "Remove PDF encryption before parsing.")
            with closing(pdfium.PdfDocument(data)) as renderer:
                limit(len(renderer) > MAX_PAGES, "page count")
                if not len(renderer) or len(renderer) != len(pdf.pages):
                    raise ParseError("malformed_pdf", "Invalid or inconsistent PDF page tree.")
                for i, src in enumerate(pdf.pages):
                    with closing(src), closing(renderer[i]) as view:
                        box = intersect(src.mediabox, src.cropbox)
                        if not area(box):
                            raise ParseError("malformed_pdf", "PDF has an invalid page rectangle.")
                        page = Page(
                            number=i + 1, width=box[2] - box[0], height=box[3] - box[1], unit="pt"
                        )
                        proc.builder.add_page(page)
                        image = partial(_render, view, proc.builder)
                        visible = src if box == src.bbox else src.crop(box)
                        proc.builder.extend(proc.page(page, Raster(image, box), visible))
    except ParseError:
        raise
    except PDFPasswordIncorrect as exc:
        raise ParseError("encrypted_file", "Remove PDF encryption before parsing.") from exc
    except Exception as exc:
        # pdfplumber wraps some pdfminer errors, including password failures.
        if isinstance(exc.__cause__, PDFPasswordIncorrect) or isinstance(
            exc.__context__, PDFPasswordIncorrect
        ):
            raise ParseError("encrypted_file", "Remove PDF encryption before parsing.") from exc
        raise ParseError("malformed_pdf", "Cannot decode this PDF. Check its structure.") from exc
