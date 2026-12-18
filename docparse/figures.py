"""Locate PDF images, vector groups and likely scan illustrations. No remote captioning."""

from __future__ import annotations

from io import BytesIO

import cv2
import numpy as np
from PIL import Image, ImageOps

from .core import (
    Builder,
    Grid,
    Raster,
    Region,
    Word,
    area,
    inside,
    intersect,
    limit,
    map_box,
    union,
)


def decode_image(data: bytes, builder: Builder, formats=None) -> Image.Image:
    with Image.open(BytesIO(data), formats=formats) as image:
        builder.charge_pixels(image.width * image.height)
        limit(getattr(image, "n_frames", 1) > 1, "image frames")
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "P") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            return canvas
        return image.convert("RGB")


def png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _box(item):
    return item["x0"], item["top"], item["x1"], item["bottom"]


def _cluster(boxes, distance):
    groups = []
    for b in boxes:
        keep = []
        for other in groups:
            grown = (b[0] - distance, b[1] - distance, b[2] + distance, b[3] + distance)
            if area(intersect(grown, other)):
                b = union([b, other])
            else:
                keep.append(other)
        groups = keep + [b]
    return groups


class Figures:
    def native(self, page, grids: list[Grid]) -> list[Region]:
        regions = []
        limit(len(page.images) > 1000, "images per page")
        for image in page.images:
            box = intersect(_box(image), page.bbox)
            if area(box) > 0 and not any(box == r.box for r in regions):
                regions.append(Region(box, "raster"))
        # Cluster related drawing commands. Ignore standalone text underlines and page borders.
        shapes = []
        for shape in [*page.curves, *page.rects, *page.lines]:
            x, y, r, b = _box(shape)
            box = intersect((x - 0.5, y - 0.5, r + 0.5, b + 0.5), page.bbox)
            if area(box) < 2 or area(box) > 0.85 * area(page.bbox):
                continue
            if any(inside(box, g.box) for g in grids):
                continue
            shapes.append(box)
        limit(len(shapes) > 5000, "vector objects")
        for box in _cluster(shapes, min(page.width, page.height) * 0.036):
            if box[2] - box[0] < 20 or box[3] - box[1] < 15:
                continue
            if any(area(intersect(box, g.box)) > 0.4 * area(box) for g in grids):
                continue
            if any(area(intersect(box, r.box)) > 0.65 * area(box) for r in regions):
                continue
            regions.append(Region(box, "vector", ["inferred_figure"]))
        return regions

    def raster(self, raster: Raster, words: list[Word], grids: list[Grid]) -> list[Region]:
        """Remove recognized text and grids before looking for contiguous visual regions."""
        image = raster.image.copy()
        image.thumbnail((1600, 1600))
        arr = np.asarray(image)
        height, width = arr.shape[:2]
        if min(width, height) < 40:
            return []
        mask = (arr.min(axis=2) < 200).astype(np.uint8)
        bounds = (0, 0, width, height)
        for box in [w.box for w in words] + [g.box for g in grids]:
            x, y, r, b = map_box(box, raster.box, bounds)
            cv2.rectangle(mask, (int(x) - 2, int(y) - 2), (int(r) + 2, int(b) + 2), 0, -1)
        k = max(5, int(min(width, height) * 0.018))
        merged = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w < width * 0.025 or h < height * 0.025 or w * h < width * height * 0.0015:
                continue
            if mask[y : y + h, x : x + w].mean() >= 0.08:
                boxes.append((x, y, x + w, y + h))
        result = []
        for b in _cluster(boxes, k * 2):
            if area(b) > 0.005 * width * height:
                result.append(Region(map_box(b, bounds, raster.box), "raster", ["inferred_figure"]))
        return result
