"""One page can contain native words, visual assets, and scanned regions together."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .core import (
    Builder,
    FigureExtractor,
    Grid,
    Layout,
    ParseError,
    Raster,
    Recognizer,
    TableExtractor,
    TextExtractor,
    Word,
    area,
    inside,
    intersect,
    limit,
)
from .figures import Figures, png
from .layout import ReadingOrder, join_words
from .schema import Element, Page, Quality
from .tables import Tables, extract_grid
from .text import BAD_TEXT, PDFText, RapidText, quality

log = logging.getLogger(__name__)


def unique_grids(grids: list[Grid]) -> list[Grid]:
    result = []
    for g in grids:
        if not any(
            area(intersect(t.box, g.box)) > 0.55 * min(area(t.box), area(g.box)) for t in result
        ):
            result.append(g)
    return result


def unresolved(page, box, flag, source="raster"):
    return Element(
        id="",
        type="unparsed",
        content="",
        page=page,
        bbox=box,
        source=source,
        quality=Quality(flags=[flag]),
    )


@dataclass
class Engines:
    text: TextExtractor = field(default_factory=PDFText)
    ocr: Recognizer = field(default_factory=RapidText)
    tables: TableExtractor = field(default_factory=Tables)
    figures: FigureExtractor = field(default_factory=Figures)
    layout: Layout = field(default_factory=ReadingOrder)


class Processor:
    def __init__(self, engines: Engines, builder: Builder):
        self.engines, self.builder = engines, builder

    def _recognize(self, raster: Raster, page: int, issues: list[Element]) -> list[Word]:
        self.builder.ocr_calls += 1
        limit(self.builder.ocr_calls > 300, "OCR calls")
        try:
            return self.engines.ocr.read(raster)
        except ParseError:
            raise
        except Exception:
            log.exception("Recognition failed on page %d", page)
            issues.append(unresolved(page, raster.box, "ocr_failed"))
            return []

    def _grids(self, method, arg, page, box, issues) -> list[Grid]:
        try:
            return method(arg)
        except ParseError:
            raise
        except Exception:
            log.exception("Table detection failed on page %d", page)
            issues.append(unresolved(page, box, "table_detection_failed"))
            return []

    def page(self, page: Page, raster: Raster, native=None) -> list[Element]:
        eng, number = self.engines, page.number
        items, words, grids, regions = [], [], [], []
        if native is not None:
            try:
                words = eng.text.words(native)
            except ParseError:
                raise
            except Exception:
                log.exception("Native extraction failed on page %d", number)
                items.append(unresolved(number, raster.box, "native_text_failed", "native"))
            grids = self._grids(eng.tables.native, native, number, raster.box, items)
            regions = eng.figures.native(native, grids)

        # A page-sized bitmap is usually the scan itself, not an independent figure.
        # A solitary scan may have been inset to leave printer margins.
        coverage = 0.5 if not words and len(regions) == 1 else 0.72
        carriers = [
            r
            for r in regions
            if r.source == "raster" and area(r.box) >= coverage * area(raster.box)
        ]
        regions = [r for r in regions if r not in carriers]
        damaged = [w for w in words if BAD_TEXT.search(w.text)]
        if damaged:
            words = [w for w in words if not BAD_TEXT.search(w.text)]
            for w in damaged:
                items.append(unresolved(number, w.box, "damaged_text_layer", "native"))
        full_scan = not words or bool(carriers) or bool(damaged)
        if full_scan:
            targets = [raster]
        else:
            targets = (
                raster.crop(r.box)
                for r in regions
                if r.source == "raster" and min(r.box[2] - r.box[0], r.box[3] - r.box[1]) >= 8
            )
        recognized = []
        for target in targets:
            grids.extend(self._grids(eng.tables.raster, target, number, target.box, items))
            for w in self._recognize(target, number, items):
                # Prefer original characters when a scan already has a searchable overlay.
                if not any(inside(t.box, w.box) or inside(w.box, t.box) for t in words):
                    recognized.append(w)
        words.extend(recognized)
        grids = unique_grids(grids)
        if full_scan:
            for r in eng.figures.raster(raster, words, grids):
                if not any(
                    area(intersect(t.box, r.box)) > 0.45 * min(area(t.box), area(r.box))
                    for t in regions
                ):
                    regions.append(r)
        loose = [w for w in words if not any(inside(w.box, g.box) for g in grids)]
        grids += self._grids(eng.tables.aligned, loose, number, raster.box, items)
        for grid in grids:
            items.append(extract_grid(grid, words, number))
        words = [w for w in loose if not any(inside(w.box, g.box) for g in grids)]

        for region in regions:
            figure_words = [w for w in words if inside(w.box, region.box)]
            q = quality(figure_words)
            q.flags.extend(region.flags)
            if any(
                e.type == "unparsed"
                and e.quality.flags == ["ocr_failed"]
                and inside(region.box, e.bbox)
                for e in items
            ):
                q.flags.append("ocr_failed")
            key = self.builder.asset(png(raster.crop(region.box).image), "")
            items.append(
                Element(
                    id="",
                    type="figure",
                    source=region.source,
                    page=number,
                    bbox=region.box,
                    asset_id=key,
                    content=join_words(figure_words),
                    quality=q,
                )
            )
            words = [w for w in words if not inside(w.box, region.box)]
        items.extend(eng.layout.blocks(words, page))
        if (
            full_scan
            and not recognized
            and not words
            and not any(e.quality.ocr_confidence is not None or e.type == "unparsed" for e in items)
        ):
            items.append(unresolved(number, raster.box, "no_readable_text"))
        # Native coordinates may have a nonzero crop origin.
        x, y, _, _ = raster.box
        for e in items:
            a, b, c, d = intersect(e.bbox, raster.box)
            e.bbox = (a - x, b - y, c - x, d - y)
        return eng.layout.order(items, page)

    def embedded(self, raster: Raster, page: int, alt: str) -> list[Element]:
        """A DOCX bitmap retains its own asset even when it contains a table."""
        issues = []
        grids = self._grids(self.engines.tables.raster, raster, page, raster.box, issues)
        words = self._recognize(raster, page, issues)
        grids += self._grids(
            self.engines.tables.aligned,
            [w for w in words if not any(inside(w.box, g.box) for g in grids)],
            page,
            raster.box,
            issues,
        )
        q = quality(words)
        if issues:
            q.flags.extend(flag for e in issues for flag in e.quality.flags)
        key = self.builder.asset(png(raster.image), alt)
        figure = Element(
            id="",
            type="figure",
            asset_id=key,
            source="docx",
            page=page,
            bbox=raster.box,
            content=join_words([w for w in words if not any(inside(w.box, g.box) for g in grids)]),
            quality=q,
        )
        return [figure] + [extract_grid(g, words, page) for g in grids] + issues
