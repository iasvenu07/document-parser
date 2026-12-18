"""Interfaces and per-document state. No extraction engine is initialized here."""

from __future__ import annotations

import base64
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Protocol

from PIL import Image

from .schema import Asset, Box, Document, Element, Format, Page, Source

MAX_BYTES = 25 * 1024**2
MAX_PAGES = 100
MAX_PIXELS = 24_000_000
MAX_CELLS = 50_000
MAX_WORDS = 20_000
MAX_ASSETS = 40 * 1024**2
MAX_ELEMENTS = 50_000


class ParseError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


def limit(exceeded: bool, name: str) -> None:
    if exceeded:
        raise ParseError("limit_exceeded", f"Exceeded {name} limit.", 413)


def union(boxes: Sequence[Box]) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def area(b: Box) -> float:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def intersect(a: Box, b: Box) -> Box:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def inside(b: Box, region: Box) -> bool:
    return region[0] <= (b[0] + b[2]) / 2 < region[2] and region[1] <= (b[1] + b[3]) / 2 < region[3]


def map_box(box: Box, src: Box, dst: Box) -> Box:
    sx = (dst[2] - dst[0]) / (src[2] - src[0])
    sy = (dst[3] - dst[1]) / (src[3] - src[1])
    return (
        dst[0] + (box[0] - src[0]) * sx,
        dst[1] + (box[1] - src[1]) * sy,
        dst[0] + (box[2] - src[0]) * sx,
        dst[1] + (box[3] - src[1]) * sy,
    )


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    box: Box
    size: float
    bold: bool = False
    confidence: float | None = None


@dataclass
class Grid:
    box: Box
    cells: list[list[Box | None]]
    method: str
    flags: list[str] = field(default_factory=list)


@dataclass
class Region:
    box: Box
    source: Source
    flags: list[str] = field(default_factory=list)


class Raster:
    """Lazy page rendering. Native-only pages do not allocate a bitmap."""

    def __init__(self, image: Image.Image | Callable[[], Image.Image], box: Box):
        self._source = image
        self.box = box

    @cached_property
    def image(self) -> Image.Image:
        return self._source() if callable(self._source) else self._source

    @property
    def pixels(self) -> Box:
        return 0, 0, self.image.width, self.image.height

    def crop(self, box: Box) -> Raster:
        clip = intersect(box, self.box)
        x0, y0, x1, y1 = map_box(clip, self.box, self.pixels)
        return Raster(self.image.crop((int(x0), int(y0), math.ceil(x1), math.ceil(y1))), clip)


class TextExtractor(Protocol):
    def words(self, page: Any) -> list[Word]: ...


class Recognizer(Protocol):
    def read(self, raster: Raster) -> list[Word]: ...


class TableExtractor(Protocol):
    def native(self, page: Any) -> list[Grid]: ...
    def raster(self, raster: Raster) -> list[Grid]: ...
    def aligned(self, words: list[Word]) -> list[Grid]: ...


class FigureExtractor(Protocol):
    def native(self, page: Any, grids: list[Grid]) -> list[Region]: ...
    def raster(self, raster: Raster, words: list[Word], grids: list[Grid]) -> list[Region]: ...


class Layout(Protocol):
    def blocks(self, words: list[Word], page: Page) -> list[Element]: ...
    def order(self, elements: list[Element], page: Page) -> list[Element]: ...


class Builder:
    def __init__(self, fmt: Format):
        self.doc = Document(format=fmt, pages=[], elements=[], assets=[])
        self.asset_bytes = 0
        self.pixels = 0
        self.ocr_calls = 0

    def add_page(self, page: Page):
        limit(page.number > MAX_PAGES, "page count")
        self.doc.pages.append(page)

    def charge_pixels(self, count: int):
        self.pixels += count
        limit(count > MAX_PIXELS or self.pixels > 300_000_000, "decoded pixels")

    def asset(self, data: bytes, alt: str, *, chart: bool = False) -> str:
        self.asset_bytes += len(data)
        limit(self.asset_bytes > MAX_ASSETS or len(self.doc.assets) >= 1000, "asset output")
        key = f"a{len(self.doc.assets) + 1}"
        self.doc.assets.append(
            Asset(
                id=key,
                alt_text=alt,
                data_base64=base64.b64encode(data).decode("ascii"),
                media_type=(
                    "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
                    if chart
                    else "image/png"
                ),
            )
        )
        return key

    def extend(self, items: list[Element]):
        limit(len(self.doc.elements) + len(items) > MAX_ELEMENTS, "element count")
        self.doc.elements.extend(items)
