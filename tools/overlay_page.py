import json
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject
from reportlab.lib.colors import HexColor, white
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

out = Path("examples")
original = Path("tests/samples/illustrated.pdf")
result = json.loads((out / "sample-json/illustrated.pdf.json").read_bytes())
pdf = PdfReader(original)
src = pdf.pages[0]
meta = result["pages"][0]
W, H = meta["width"], meta["height"]
assert meta["unit"] == "pt" and list(src.cropbox) == [0, 0, W, H] and src.rotation == 0
items = {i["id"]: i for i in result["elements"] if i["page"] == 1}
assert len(items) == 7
faces = {"Medium": "seguisb.ttf", "Bold": "segoeuib.ttf"}
for face, file in faces.items():
    font_file = Path("C:/Windows/Fonts") / file
    if font_file.exists():
        pdfmetrics.registerFont(TTFont(face, str(font_file)))
    else:
        pdfmetrics.registerFont(pdfmetrics.Font(face, "Helvetica-Bold", "WinAnsiEncoding"))

ink = {
    k: HexColor(v)
    for k, v in {
        "heading": "#195BCD",
        "caption": "#BE4904",
        "table": "#007868",
        "figure": "#7139B8",
        "guide": "#56657A",
        "text": "#24364B",
        "rule": "#BBC9D7",
    }.items()
}
data = BytesIO()
c = Canvas(data, pagesize=(W, H), invariant=True)
c.addLiteral("/OC /Extraction BDC")


def line(x1, y1, x2, y2, col, stroke=1):
    c.setStrokeColor(col)
    c.setLineWidth(stroke)
    c.line(x1, H - y1, x2, H - y2)


def label(x, base, text, col, font="Medium", size=11, center=False):
    c.setFont(font, size)
    c.setFillColor(col)
    (c.drawCentredString if center else c.drawString)(x, H - base, text)


def arrow(x, y, col):
    c.setFillColor(col)
    p = c.beginPath()
    p.moveTo(x, H - y)
    p.lineTo(x + 6, H - y + 3.25)
    p.lineTo(x + 6, H - y - 3.25)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def bracket(cap, target):
    x = cap["bbox"][2]
    yc = sum(cap["bbox"][1::2]) / 2
    xt = target["bbox"][2]
    yt = sum(target["bbox"][1::2]) / 2
    spine = max(xt + 22, 302)
    cy = (yc + yt) / 2
    assert x < spine and cap["id"] == target["caption_id"]
    col = ink["guide"]
    c.saveState()
    c.setLineWidth(1.15)
    c.setLineJoin(1)
    c.setStrokeColor(col)
    c.setDash(4, 3)
    p = c.beginPath()
    p.moveTo(x + 4, H - yc)
    p.lineTo(spine, H - yc)
    p.lineTo(spine, H - yt)
    p.lineTo(xt + 6, H - yt)
    c.drawPath(p)
    c.restoreState()
    c.setFillColor(ink["caption"])
    c.circle(x + 4, H - yc, 2.1, fill=1, stroke=0)
    arrow(xt + 1.4, yt, ink[target["type"]])
    # Caption and target IDs are sourced from the JSON links.
    left = spine + 14
    label(left, cy + 4, cap["id"], ink["caption"], "Bold", 12)
    line(left + 19, cy, left + 34, cy, col, 1.2)
    line(left + 30, cy - 3.8, left + 34, cy, col, 1.2)
    line(left + 30, cy + 3.8, left + 34, cy, col, 1.2)
    label(left + 40, cy + 4, target["id"], ink[target["type"]], "Bold", 12)


for k, item in items.items():
    x, y, r, b = item["bbox"]
    assert 0 < x < r < W and 0 < y < b < H
    col = ink[item["type"]]
    mid = (y + b) / 2
    c.setStrokeColor(col)
    c.setLineWidth({"heading": 1.1, "caption": 0.8, "table": 1.6, "figure": 1.25}[item["type"]])
    c.rect(x, H - b, r - x, b - y, stroke=1, fill=0)
    line(45, mid, x, mid, col, 1)
    c.setFillColor(col)
    c.roundRect(17, H - mid - 9, 29, 18, 3, stroke=0, fill=1)
    label(31.5, mid + 4, k, white, "Bold", 12, True)
    if item["type"] == "caption":
        bracket(item, items[item["target_id"]])
        print("caption", k, "->", item["target_id"])

line(60, 701, 540, 701, ink["rule"], 0.8)
for x, kind in zip([60, 158, 241, 326], ["heading", "table", "figure", "caption"]):
    c.setStrokeColor(ink[kind])
    c.setLineWidth(1.5)
    c.rect(x, H - 731, 11, 11, stroke=1, fill=0)
    label(x + 18, 729.5, kind.title(), ink["text"], size=11)
c.setDash(3, 2)
line(431, 725.5, 446, 725.5, ink["guide"], 1.2)
c.setDash()
arrow(427, 725.5, ink["guide"])
label(453, 729.5, "Caption link", ink["text"], size=11)
c.addLiteral("EMC")
c.save()

# Keep the page in its native coordinate system. Make the markup a switchable PDF layer.
writer = PdfWriter()
page = writer.add_page(src)
page.merge_page(PdfReader(data).pages[0])
N = NameObject
layer = writer._add_object(
    DictionaryObject(
        {N("/Type"): N("/OCG"), N("/Name"): TextStringObject("Element boxes and caption links")}
    )
)
page["/Resources"][N("/Properties")] = DictionaryObject({N("/Extraction"): layer})
writer.root_object[N("/OCProperties")] = DictionaryObject(
    {
        N("/OCGs"): ArrayObject([layer]),
        N("/D"): DictionaryObject(
            {N("/Order"): ArrayObject([layer]), N("/ON"): ArrayObject([layer])}
        ),
    }
)
writer.pdf_header = "%PDF-1.7"
writer.add_metadata({"/Title": "Regional sales | Extracted layout and caption links"})
dest = out / "illustrated-page-1-overlay.pdf"
writer.write(dest)
check = PdfReader(dest)
page = check.pages[0]
assert all(s in page.extract_text() for s in src.extract_text().splitlines())
assert len(check.pages) == 1 and list(page.cropbox) == list(src.cropbox)
assert b"/OC /Extraction BDC" in page.get_contents().get_data()
rects = [tuple(map(float, args)) for args, op in page.get_contents().operations if op == b"re"]
for item in items.values():
    l, t, r, b = item["bbox"]
    expected = (l, H - b, r - l, b - t)
    assert any(max(abs(a - b) for a, b in zip(rect, expected)) < 0.0001 for rect in rects)
print("All source text and 7 exact bounding rectangles verified.")
