"""Regression tests for source coordinates and ambiguous regions."""

from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from docparse import pdf
from docparse.core import Grid, ParseError, Word
from docparse.pipeline import Parser
from docparse.processing import Engines
from docparse.tables import Tables, extract_grid


def test_pdf_crop_is_relative_to_visible_page(samples, monkeypatch):
    reader = PdfReader(samples / "native.pdf")
    page = reader.pages[0]
    page.cropbox.lower_left = (30, 60)
    page.cropbox.upper_right = (550, 780)
    out = BytesIO()
    writer = PdfWriter()
    writer.add_page(page)
    writer.write(out)

    def no_render(*args):
        raise AssertionError("No raster needed for this PDF")

    monkeypatch.setattr(pdf, "_render", no_render)
    result = Parser().parse(out.getvalue())
    assert (result.pages[0].width, result.pages[0].height) == (520, 720)
    assert result.elements[0].bbox[:2] == pytest.approx((30, 15.968), abs=0.05)


def test_heading_rank_is_document_wide():
    stream = BytesIO()
    c = Canvas(stream, pagesize=(500, 700))
    for text, size in [("Annual report", 24), ("Regional results", 16), ("Appendix", 24)]:
        c.setFont("Helvetica-Bold", size)
        c.drawString(40, 640, text)
        c.setFont("Helvetica", 11)
        c.drawString(40, 604, "Sales by country")
        c.showPage()
    c.save()
    d = Parser().parse(stream.getvalue())
    title, sub, appendix = [e for e in d.elements if e.type == "heading"]
    assert sub.parent_section == title.id and sub.level == 2
    assert appendix.level == 1 and appendix.parent_section is None


def test_inset_scan_retains_paragraphs(samples):
    stream = BytesIO()
    c = Canvas(stream, pagesize=(600, 800))
    c.drawImage(ImageReader(str(samples / "invoice.jpg")), 60, 80, 480, 640)
    c.save()
    d = Parser().parse(stream.getvalue())
    invoice = next(e for e in d.elements if "2048" in str(e.content))
    assert invoice.type == "paragraph" and invoice.source == "ocr"
    assert not d.assets


def test_ambiguous_cell_assignment():
    g = Grid(
        (0, 0, 200, 100),
        [[(0, 0, 100, 50), (100, 0, 200, 50)], [(0, 50, 200, 100), None]],
        "pdf_grid",
    )
    w = Word("one two", (60, 10, 142, 35), 25, confidence=0.92)
    e = extract_grid(g, [w], 1)
    assert e.content.rows == [["", "one two"], ["", None]]
    assert e.content.spans[0].column_span == 2
    assert "ambiguous_cell_text" in e.quality.flags
    assert "sparse_table" in e.quality.flags


def test_intermittent_detector_failure_does_not_discard_text(samples):
    class FailingTables(Tables):
        def native(self, page):
            raise RuntimeError("mock detector failure")

    d = Parser(Engines(tables=FailingTables())).parse((samples / "native.pdf").read_bytes())
    assert any(e.content == "Operations" for e in d.elements)
    assert any(
        e.type == "unparsed" and "table_detection_failed" in e.quality.flags for e in d.elements
    )


def test_oversized_image_header_rejected_before_ocr(monkeypatch):
    from docparse import core

    monkeypatch.setattr(core, "MAX_PIXELS", 999)
    buf = BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, "PNG")
    with pytest.raises(ParseError) as error:
        Parser().parse(buf.getvalue())
    assert error.value.status == 413
