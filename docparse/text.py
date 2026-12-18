"""Native tokens and local ONNX recognition, both in page coordinates."""

from __future__ import annotations

import re
from functools import cached_property

import cv2
import numpy as np

from .core import MAX_WORDS, ParseError, Raster, Word, area, intersect, limit, map_box
from .schema import Quality

BAD_TEXT = re.compile(r"\(cid:\d+\)|[\x00-\x08\x0b-\x1f\ufffd]")


def clean(text: str) -> str:
    return " ".join(text.split())


class PDFText:
    def words(self, page) -> list[Word]:
        limit(len(page.chars) > 120_000, "PDF characters per page")
        tokens = page.dedupe_chars().extract_words(
            x_tolerance_ratio=0.22, y_tolerance=3, extra_attrs=["size", "fontname"]
        )
        limit(len(tokens) > MAX_WORDS, "words per page")
        words = []
        for t in tokens:
            box = intersect(page.bbox, (t["x0"], t["top"], t["x1"], t["bottom"]))
            text = clean(t["text"])
            if text and area(box):
                words.append(Word(text, box, t["size"], "bold" in t["fontname"].lower()))
        return words


class RapidText:
    @cached_property
    def engine(self):
        try:
            from rapidocr import RapidOCR

            return RapidOCR(
                params={
                    "Global.text_score": 0.0,
                    "Global.log_level": "error",
                    "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                }
            )
        except Exception as exc:
            raise ParseError("ocr_unavailable", "Could not load local OCR models.", 503) from exc

    def read(self, raster: Raster) -> list[Word]:
        bgr = cv2.cvtColor(np.asarray(raster.image), cv2.COLOR_RGB2BGR)
        result = self.engine(bgr)
        if result.boxes is None:
            return []
        items = []
        for polygon, value, score in zip(result.boxes, result.txts, result.scores, strict=True):
            x0, y0 = polygon.min(axis=0)
            x1, y1 = polygon.max(axis=0)
            box = intersect(raster.box, map_box((x0, y0, x1, y1), raster.pixels, raster.box))
            if area(box) and clean(value) and np.isfinite(score):
                items.append(
                    Word(
                        clean(value),
                        tuple(map(float, box)),
                        float(box[3] - box[1]),
                        confidence=float(np.clip(score, 0, 1)),
                    )
                )
        limit(len(items) > MAX_WORDS, "OCR regions")
        return items


def quality(words: list[Word]) -> Quality:
    scores = [w.confidence for w in words if w.confidence is not None]
    q = Quality()
    if scores:
        q.ocr_confidence = round(float(np.average(scores)), 4)
        if min(scores) < 0.75:
            q.flags.append("low_ocr_confidence")
    if any(BAD_TEXT.search(w.text) for w in words):
        q.flags.append("damaged_text_layer")
    return q


def source(words: list[Word]):
    n = sum(w.confidence is not None for w in words)
    return "native" if not n else "ocr" if n == len(words) else "mixed"
