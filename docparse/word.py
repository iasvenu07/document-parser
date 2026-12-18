"""Native WordprocessingML. Keep source anchors even where pagination is estimated."""

from __future__ import annotations

import math
import re
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table as WordTable
from docx.text.paragraph import Paragraph
from lxml import etree
from PIL import Image

from .core import MAX_CELLS, ParseError, Raster, limit
from .figures import decode_image
from .layout import CAPTION, LIST
from .processing import Processor, unresolved
from .schema import Element, Page, Quality, Span
from .tables import table_data


def _validated_package(data: bytes):
    with ZipFile(BytesIO(data)) as package:
        parts = package.infolist()
        limit(
            len(parts) > 2000 or sum(p.file_size for p in parts) > 100 * 1024**2, "DOCX expansion"
        )
        if any(p.flag_bits & 1 for p in parts):
            raise ParseError("encrypted_file", "Remove DOCX encryption before parsing.")
        if "word/document.xml" not in package.namelist():
            raise ParseError("unsupported_format", "Expected a Word DOCX package.", 415)
        if "[Content_Types].xml" not in package.namelist():
            raise ParseError("malformed_docx", "Missing DOCX content types.")
        if any(p.filename.endswith("vbaProject.bin") for p in parts):
            raise ParseError("unsupported_format", "Macro-enabled Word files are unsupported.", 415)
        for part in parts:
            if part.filename.endswith((".xml", ".rels")):
                limit(part.file_size > 16 * 1024**2, "DOCX XML size")
                raw = package.read(part)
                if b"<!DOCTYPE" in raw.replace(b"\0", b""):
                    raise ParseError(
                        "malformed_docx", "DOCX contains a prohibited XML declaration."
                    )
    return Document(BytesIO(data))


def _style(p: Paragraph, text):
    name = p.style.name if p.style is not None else ""
    heading = re.match(r"Heading\s*(\d+)", name, re.IGNORECASE)
    outline = p._p.find("./" + qn("w:pPr") + "/" + qn("w:outlineLvl"))
    if heading or name == "Title":
        return "heading", int(heading[1]) if heading else 1, None
    if outline is not None and int(outline.get(qn("w:val"), "9")) < 9:
        return "heading", int(outline.get(qn("w:val"))) + 1, None
    if name.lower() == "caption" or CAPTION.match(text):
        return "caption", None, None
    numbering = p._p.find("./" + qn("w:pPr") + "/" + qn("w:numPr"))
    if numbering is not None:
        num = numbering.find(qn("w:numId"))
        depth = numbering.find(qn("w:ilvl"))
        if num is not None and num.get(qn("w:val")) != "0":
            return (
                "list_item",
                int(depth.get(qn("w:val"))) + 1 if depth is not None else 1,
                ("docx-" + num.get(qn("w:val"))),
            )
    if name.startswith(("List Bullet", "List Number")) or LIST.match(text):
        return "list_item", int(name[-1]) if name[-1:].isdigit() else 1, None
    return "paragraph", None, None


def _native_grid(table: WordTable):
    n, m = len(table.rows), len(table.columns)
    limit(n * m > MAX_CELLS, "table cells")
    if not n or not m:
        raise ValueError("Empty table")
    values = [[None] * m for _ in range(n)]
    q = Quality(table_method="docx_grid")
    positions = {}
    for r, row in enumerate(table.rows):
        if (
            row.grid_cols_before or row.grid_cols_after
        ) and "omitted_grid_positions" not in q.flags:
            q.flags.append("omitted_grid_positions")
        for c, cell in enumerate(row.cells, row.grid_cols_before):
            group = positions.setdefault(cell._tc, [])
            if not group:
                values[r][c] = cell.text.strip()
                if cell.tables and "nested_table" not in q.flags:
                    q.flags.append("nested_table")
            group.append((r, c))
    spans = [
        Span(
            row=group[0][0],
            column=group[0][1],
            row_span=group[-1][0] - group[0][0] + 1,
            column_span=group[-1][1] - group[0][1] + 1,
        )
        for group in positions.values()
        if len(group) > 1
    ]
    return table_data(values, spans, q), q


class Flow:
    def __init__(self, doc, proc: Processor):
        self.doc, self.proc, self.builder = doc, proc, proc.builder
        self.builder.doc.warnings.append("docx_estimated_pagination_and_boxes")
        self.section = 0
        self.new_page()

    def new_page(self):
        section = self.doc.sections[self.section]

        def points(val, fallback):
            return val.pt if val is not None else fallback

        w, h = points(section.page_width, 612), points(section.page_height, 792)
        self.x = points(section.left_margin, 72)
        self.top = self.y = points(section.top_margin, 72)
        self.bottom = h - points(section.bottom_margin, 72)
        self.width = w - self.x - points(section.right_margin, 72)
        if min(self.width, self.bottom - self.top) < 10 or self.x < 0 or self.y < 0:
            raise ParseError("malformed_docx", "Invalid DOCX section dimensions.")
        self.page = len(self.builder.doc.pages) + 1
        self.builder.add_page(
            Page(number=self.page, width=w, height=h, unit="pt", geometry="estimated_flow")
        )

    def place(self, height, width=None):
        if self.y + height > self.bottom and self.y > self.top:
            self.new_page()
        x, y = self.x, self.y
        width = min(self.width, width or self.width)
        bottom = min(self.bottom, y + max(1, height))
        self.y = bottom + 6
        return (x, y, x + width, bottom)

    def emit(self, items, anchor):
        for e in items:
            e.anchor = anchor
            e.quality.flags.append("estimated_geometry")
        self.builder.extend(items)

    def paragraph(self, p, anchor):
        if p.paragraph_format.page_break_before and self.y > self.top:
            self.new_page()
        text = []

        def flush():
            value = "".join(text).strip()
            text.clear()
            if not value:
                return
            kind, level, list_id = _style(p, value)
            size = 16 if kind == "heading" else 11
            n = sum(
                max(1, math.ceil(len(line) * size * 0.51 / self.width))
                for line in value.splitlines()
            )
            box = self.place(n * size * 1.25)
            self.emit(
                [
                    Element(
                        id="",
                        type=kind,
                        content=value,
                        bbox=box,
                        page=self.page,
                        level=level,
                        list_id=list_id,
                        source="docx",
                    )
                ],
                anchor,
            )

        # Visit run children in sequence to preserve inline images, links and manual breaks.
        for run in p._p.xpath("./w:r | ./w:hyperlink/w:r | ./w:ins/w:r | ./w:fldSimple/w:r"):
            for node in run:
                if node.tag == qn("w:t"):
                    text.append(node.text or "")
                elif node.tag == qn("w:tab"):
                    text.append("\t")
                elif node.tag == qn("w:br"):
                    if node.get(qn("w:type")) == "page":
                        flush()
                        self.new_page()
                    else:
                        text.append("\n")
                elif node.tag in (qn("w:drawing"), qn("w:pict"), qn("w:object")):
                    flush()
                    self.drawing(node)
        flush()

    def drawing(self, node):
        anchor = node.getroottree().getpath(node)
        extent = next(node.iter(qn("wp:extent")), None)
        props = next(node.iter(qn("wp:docPr")), None)
        alt = (props.get("descr") or props.get("title") or "") if props is not None else ""
        w, h = (
            (max(1, int(extent.get(k)) / 12700) for k in ("cx", "cy"))
            if extent is not None
            else (144, 96)
        )
        factor = min(1, self.width / w, (self.bottom - self.top) / h)
        box = self.place(h * factor, w * factor)
        links = [
            n
            for n in node.iter()
            if n.tag in {qn("a:blip"), qn("c:chart"), "{urn:schemas-microsoft-com:vml}imagedata"}
        ]
        if not links:
            self.emit([unresolved(self.page, box, "unsupported_drawing", "docx")], anchor)
        for child in links:
            rel = child.get(qn("r:embed")) or child.get(qn("r:id"))
            part = self.doc.part.related_parts.get(rel)
            if part is None:
                self.emit([unresolved(self.page, box, "missing_or_external_asset", "docx")], anchor)
            elif child.tag == qn("c:chart"):
                root = etree.fromstring(
                    part.blob, etree.XMLParser(resolve_entities=False, no_network=True)
                )
                title = " ".join(t.text for t in root.iter(qn("a:t")) if t.text)
                key = self.builder.asset(part.blob, alt or title, chart=True)
                self.emit(
                    [
                        Element(
                            id="",
                            type="figure",
                            page=self.page,
                            bbox=box,
                            asset_id=key,
                            source="docx",
                            content=title,
                            quality=Quality(flags=["chart_xml_only"]),
                        )
                    ],
                    anchor,
                )
            else:
                try:
                    im = decode_image(
                        part.blob,
                        self.builder,
                        formats=("PNG", "JPEG", "GIF", "BMP", "TIFF", "WEBP"),
                    )
                except (OSError, ValueError):
                    self.emit([unresolved(self.page, box, "unreadable_image", "docx")], anchor)
                    continue
                self.emit(self.proc.embedded(Raster(im, box), self.page, alt), anchor)

    def table(self, table, anchor):
        try:
            data, q = _native_grid(table)
        except (ValueError, IndexError, AttributeError):
            box = self.place(24)
            self.emit([unresolved(self.page, box, "invalid_table", "docx")], anchor)
            return
        height = 20 * len(data.rows)
        if height > self.bottom - self.top:
            q.flags.append("table_extends_past_page")
        box = self.place(height)
        self.emit(
            [
                Element(
                    id="",
                    type="table",
                    source="docx",
                    content=data,
                    page=self.page,
                    bbox=box,
                    quality=q,
                )
            ],
            anchor,
        )
        for node in table._tbl.xpath("./w:tr/w:tc/w:p//w:drawing | ./w:tr/w:tc/w:p//w:pict"):
            self.drawing(node)
        for nested in table._tbl.xpath("./w:tr/w:tc/w:tbl"):
            self.table(WordTable(nested, table), nested.getroottree().getpath(nested))

    def run(self):
        for block in self.doc.iter_inner_content():
            el = block._element
            anchor = el.getroottree().getpath(el)
            if isinstance(block, Paragraph):
                self.paragraph(block, anchor)
                if el.xpath("./w:pPr/w:sectPr") and self.section + 1 < len(self.doc.sections):
                    self.section += 1
                    self.new_page()
            else:
                self.table(block, anchor)
        if not self.builder.doc.elements:
            self.emit(
                [
                    unresolved(
                        1,
                        (self.x, self.top, self.x + self.width, self.bottom),
                        "no_readable_content",
                        "docx",
                    )
                ],
                "/w:document/w:body",
            )


def parse_docx(data: bytes, proc: Processor):
    try:
        doc = _validated_package(data)
        Flow(doc, proc).run()
    except (ParseError, Image.DecompressionBombError):
        raise
    except (
        BadZipFile,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
        OSError,
        etree.XMLSyntaxError,
        RuntimeError,
        NotImplementedError,
    ) as exc:
        raise ParseError("malformed_docx", "Cannot decode this DOCX package.") from exc
