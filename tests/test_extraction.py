"""End-to-end checks use physical fixtures and the actual local OCR engine."""

import base64
import io

import pytest
from docx import Document as Word
from PIL import Image

from docparse.core import Word as Token
from docparse.pipeline import Parser
from docparse.processing import Engines
from docparse.schema import Document
from docparse.tables import Tables, extract_grid

EXPECTED = [["Region", "Orders"], ["East", "123"], ["West", "456"]]


def test_hierarchy_and_continuation(parse_sample):
    d = parse_sample("native.pdf")
    first, second, para, a, b, tail = d.elements
    assert first.type == second.type == "heading"
    assert (first.level, second.level) == (1, 2)
    assert first.parent_section is None and second.parent_section == first.id
    assert para.content == "The first line of the report continues on the next line."
    assert para.parent_section == tail.parent_section == second.id
    assert a.type == b.type == "list_item" and a.list_id == b.list_id and a.list_id
    assert tail.page == 2 and not d.assets
    assert all(e.source == "native" for e in d.elements)


def test_column_order(parse_sample):
    d = parse_sample("columns.pdf")
    assert [e.content for e in d.elements[1:]] == [
        f"{side} column paragraph {n}." for side in ["Left", "Right"] for n in range(1, 4)
    ]
    assert {e.parent_section for e in d.elements[1:]} == {d.elements[0].id}


@pytest.mark.parametrize(("name", "unit"), [("scanned.pdf", "pt"), ("invoice.jpg", "px")])
def test_real_ocr(parse_sample, name, unit):
    doc = parse_sample(name)
    assert doc.pages[0].unit == unit
    assert not doc.assets
    item = next(e for e in doc.elements if "2048" in str(e.content))
    assert item.source == "ocr" and "invoice" in item.content.lower()
    assert item.quality.ocr_confidence > 0.75
    assert 0.17 < item.bbox[1] / doc.pages[0].height < 0.25


def test_detected_grid(parse_sample):
    doc = parse_sample("grid.png")
    (table,) = doc.elements
    assert table.type == "table" and table.content.rows == EXPECTED
    assert table.quality.table_method == "raster_grid"
    assert table.quality.ocr_confidence > 0.70 and table.quality.filled_fraction == 1
    assert "inferred_grid" in table.quality.flags


def test_native_table_raster_and_vector_assets(parse_sample):
    doc = parse_sample("illustrated.pdf")
    (table,) = [e for e in doc.elements if e.type == "table"]
    assert table.content.rows == EXPECTED
    assert table.quality.table_method == "pdf_grid" and table.quality.filled_fraction == 1
    figs = [e for e in doc.elements if e.type == "figure"]
    assert [f.source for f in figs] == ["raster", "vector"]
    assert len(doc.assets) == 2
    by_id = {e.id: e for e in doc.elements}
    for t in [table, *figs]:
        caption = by_id[t.caption_id]
        assert caption.type == "caption" and caption.target_id == t.id
        if t.type == "figure":
            asset = next(a for a in doc.assets if a.id == t.asset_id)
            assert asset.alt_text == caption.content
            with Image.open(io.BytesIO(base64.b64decode(asset.data_base64, validate=True))) as im:
                assert im.format == "PNG" and im.width > im.height
    assert not any(e.type == "paragraph" for e in doc.elements)


def test_mixed_page(parse_sample):
    d = parse_sample("mixed.pdf")
    heading, receipt, caption = d.elements
    assert heading.source == caption.source == "native"
    assert receipt.quality.ocr_confidence > 0.75 and "2048" in receipt.content
    assert receipt.caption_id == caption.id
    assert receipt.bbox == (60, 150, 540, 350)


def test_docx_native_merge_and_anchor(parse_sample):
    d = parse_sample("report.docx")
    assert len(d.pages) == 2 and d.pages[0].geometry == "estimated_flow"
    assert all(e.anchor.startswith("/w:document/w:body/") for e in d.elements)
    assert all("estimated_geometry" in e.quality.flags for e in d.elements)
    title, para, t, fig, cap, h, action = d.elements
    assert para.content == "Orders by region" and para.parent_section == title.id
    assert t.content.rows == [
        ["Results", None, None],
        ["Area", "Units", "Code"],
        ["East", "14", "001"],
    ]
    (span,) = t.content.spans
    assert (span.row, span.column, span.column_span) == (0, 0, 3)
    assert t.quality.table_method == "docx_grid"
    assert fig.caption_id == cap.id and fig.asset_id == d.assets[0].id
    assert h.parent_section == title.id and action.parent_section == h.id
    assert action.type == "list_item" and action.page == 2


def test_row_span_and_blanks():
    doc = Word()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(1, 0)).text = "A"
    table.cell(0, 1).text = "15"
    out = io.BytesIO()
    doc.save(out)
    (t,) = Parser().parse(out.getvalue()).elements
    assert t.content.rows == [["A", "15"], [None, ""]]
    assert t.content.spans[0].row_span == 2
    assert t.quality.filled_fraction == pytest.approx(2 / 3, abs=0.0001)


def test_aligned_table_and_prose():
    tokens = [
        Token(text, (x, y, x + 20, y + 10), 10)
        for i, pair in enumerate([["Area", "Code"], ["A", "001"], ["B", "002"]], 1)
        for y in [i * 16]
        for x, text in zip((20, 130), pair)
    ]
    (g,) = Tables().aligned(tokens)
    e = extract_grid(g, tokens, 1)
    assert e.content.rows[2][1] == "002" and "inferred_borderless_table" in e.quality.flags
    prose = [Token("text", w.box, 10) for w in tokens]
    assert Tables().aligned(prose) == []


def test_can_swap_ocr_and_flag_failures(samples):
    class Stub:
        def read(self, raster):
            return [Token("uncertain", (100, 40, 280, 60), 20, confidence=0.37)]

    class Broken:
        def read(self, raster):
            raise RuntimeError("mock OCR failure")

    im = Image.new("RGB", (500, 300), "white")
    stream = io.BytesIO()
    im.save(stream, "PNG")
    (e,) = Parser(Engines(ocr=Stub())).parse(stream.getvalue()).elements
    assert e.quality.ocr_confidence == 0.37 and "low_ocr_confidence" in e.quality.flags
    parser = Parser(Engines(ocr=Broken()))
    (failed,) = parser.parse(stream.getvalue()).elements
    assert failed.type == "unparsed" and "ocr_failed" in failed.quality.flags
    native = parser.parse((samples / "native.pdf").read_bytes())
    assert all(e.type != "unparsed" for e in native.elements)


def test_roundtrip_and_source_bounds(samples, parse_sample):
    for f in samples.iterdir():
        d = parse_sample(f.name)
        assert Document.model_validate_json(d.model_dump_json()) == d
        ids = {e.id for e in d.elements}
        assert len(ids) == len(d.elements)
        assert {a.id for a in d.assets} == {e.asset_id for e in d.elements if e.asset_id}
        for e in d.elements:
            p = d.pages[e.page - 1]
            x, y, r, b = e.bbox
            assert 0 <= x < r <= p.width + 0.001 and 0 <= y < b <= p.height + 0.001
            assert all(
                ref is None or ref in ids for ref in (e.target_id, e.parent_section, e.caption_id)
            )
