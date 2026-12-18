"""Regenerate all test inputs with python tests/make_samples.py from the project root."""

from contextlib import closing
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).parent / "samples"
ROOT.mkdir(exist_ok=True)
SIZE = (600, 800)


def pdf(name):
    return Canvas(str(ROOT / name), pagesize=SIZE, invariant=1)


def label(c, x, y, text, size=12, bold=False):
    c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    c.drawString(x, 800 - y, text)


def raster(draw):
    buffer = BytesIO()
    c = Canvas(buffer, pagesize=SIZE, invariant=1)
    draw(c)
    c.save()
    with (
        closing(pdfium.PdfDocument(buffer.getvalue())) as doc,
        closing(doc[0]) as page,
        closing(page.render(scale=2)) as bitmap,
    ):
        return bitmap.to_pil().convert("RGB")


def grid(c):
    for x in (60, 270, 440):
        c.line(x, 800 - 110, x, 800 - 242)
    for y in (110, 154, 198, 242):
        c.line(60, 800 - y, 440, 800 - y)
    for i, (name, value) in enumerate([("Region", "Orders"), ("East", "123"), ("West", "456")]):
        label(c, 76, 139 + i * 44, name, 17)
        label(c, 290, 139 + i * 44, value, 17)


def build():
    c = pdf("native.pdf")
    label(c, 60, 55, "Operations", 24, True)
    label(c, 60, 101, "Team notes", 17, True)
    label(c, 60, 135, "The first line of the report continues")
    label(c, 60, 150, "on the next line.")
    label(c, 60, 185, "1. Check inventory")
    label(c, 60, 205, "2. Update records")
    c.showPage()
    label(c, 60, 65, "The section continues here.")
    c.save()

    c = pdf("columns.pdf")
    label(c, 40, 62, "Operations across the two regional offices", 23, True)
    for i in range(3):
        # Draw right before left, interleaving as a deliberately bad content stream.
        label(c, 315, 128 + i * 40, f"Right column paragraph {i + 1}.")
        label(c, 40, 128 + i * 40, f"Left column paragraph {i + 1}.")
    c.save()

    def invoice(c):
        label(c, 70, 110, "Delivery report", 30, True)
        label(c, 70, 187, "Invoice number 2048", 22)
        label(c, 70, 245, "Shipment received", 22)

    scan = raster(invoice)
    scan.save(ROOT / "invoice.jpg", quality=95)
    c = pdf("scanned.pdf")
    c.drawImage(ImageReader(scan), 0, 0, 600, 800)
    c.save()
    raster(grid).save(ROOT / "grid.png")

    badge = Image.new("RGB", (420, 210), "#ecf4fb")
    draw = ImageDraw.Draw(badge)
    for i, v in enumerate([68, 130, 85, 156]):
        draw.rectangle((40 + 90 * i, 186 - v, 96 + 90 * i, 186), fill="#206672")
    draw.line((15, 187, 400, 187), fill="#182240", width=4)
    c = pdf("illustrated.pdf")
    label(c, 60, 54, "Regional sales", 22, True)
    label(c, 60, 92, "Table 1. Orders by region", 11)
    grid(c)
    c.drawImage(ImageReader(badge), 60, 800 - 405, 210, 105)
    label(c, 60, 426, "Figure 1. Distribution of orders", 11)
    for i, v in enumerate([40, 80, 50, 95]):
        c.setFillColorRGB(0.12, 0.28, 0.5)
        c.rect(65 + 40 * i, 800 - 570, 26, v, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    label(c, 60, 594, "Figure 2. Quarterly trend", 11)
    c.save()

    c = pdf("mixed.pdf")
    label(c, 60, 70, "Dispatch", 24, True)
    c.drawImage(ImageReader(scan.crop((60, 150, 1020, 550))), 60, 800 - 350, 480, 200)
    label(c, 60, 380, "Figure 1. Scanned delivery receipt")
    c.save()

    buf = BytesIO()
    badge.save(buf, "PNG")
    doc = Document()
    doc.add_heading("Sales", 1)
    doc.add_paragraph("Orders by region")
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "Results"
    for i, row in enumerate([["Area", "Units", "Code"], ["East", "14", "001"]], 1):
        for j, t in enumerate(row):
            table.cell(i, j).text = t
    doc.add_picture(buf, width=Inches(3))
    doc.add_paragraph("Figure 1. Orders by period", style="Caption")
    doc.add_page_break()
    doc.add_heading("Actions", 2)
    doc.add_paragraph("Confirm totals", style="List Bullet")
    doc.save(ROOT / "report.docx")


if __name__ == "__main__":
    build()
