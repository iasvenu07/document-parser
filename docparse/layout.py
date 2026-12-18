"""Geometric line grouping, recursive whitespace cuts and document-level linking."""

from __future__ import annotations

import re
from itertools import groupby

import numpy as np

from .core import Box, Word, union
from .schema import Document, Element, Page
from .text import quality, source

CAPTION = re.compile(
    r"^(fig(?:ure)?|chart|image|plate|table|exhibit)\.?\s*[\dIVX]+[a-z]?\b", re.IGNORECASE
)
LIST = re.compile(r"^(?:[•◦▪‣●–*-]|\(?\d{1,3}[.)]|[A-Za-z][.)])\s+")
SECTION = re.compile(r"^(\d+(?:\.\d+)+)\.?\s+")


def rows(words: list[Word]) -> list[list[Word]]:
    """Collect baseline peers even if the source content stream is out of order."""
    lines = []
    center = height = 0
    for w in sorted(words, key=lambda w: w.box[1] + w.box[3]):
        mid = (w.box[1] + w.box[3]) / 2
        h = w.box[3] - w.box[1]
        if not lines or mid - center > 0.52 * min(height, h):
            lines.append([])
            center, height = mid, h
        lines[-1].append(w)
    return [sorted(line, key=lambda w: w.box[0]) for line in lines]


def split_line(line: list[Word], gap: float = 1.6) -> list[list[Word]]:
    groups = []
    for i, w in enumerate(line):
        prev = line[i - 1]
        if i == 0 or w.box[0] - prev.box[2] > gap * max(1, min(w.size, prev.size)):
            groups.append([])
        groups[-1].append(w)
    return groups


def join_words(words: list[Word]) -> str:
    return "\n".join(" ".join(w.text for w in line) for line in rows(words))


def _cut(items: list[Element], axis: int, minimum: float):
    """Largest empty stripe. A vertical cut needs content on both sides at similar y."""
    ordered = sorted(items, key=lambda x: x.bbox[axis])
    edge = ordered[0].bbox[axis + 2]
    best, index = minimum, None
    for i, b in enumerate(ordered[1:], 1):
        gap = b.bbox[axis] - edge
        if gap > best:
            best, index = gap, i
        edge = max(edge, b.bbox[axis + 2])
    if index is None:
        return None
    left, right = ordered[:index], ordered[index:]
    if axis == 0:
        a, b = _extent(left), _extent(right)
        if min(a[3], b[3]) <= max(a[1], b[1]):
            return None
    return left, right


def _extent(items: list[Element]) -> Box:
    return union([e.bbox for e in items])


def _ordered(items: list[Element], gutter: float, depth=0) -> list[Element]:
    if len(items) < 2:
        return items
    if depth < 48:
        cut = _cut(items, 0, gutter) or _cut(items, 1, 0)
        if cut:
            return [e for part in cut for e in _ordered(part, gutter, depth + 1)]
    return sorted(items, key=lambda e: (e.bbox[1], e.bbox[0]))


def _continues(prev: Element, nxt: Element, size: float) -> bool:
    if nxt.type != "paragraph" or prev.type not in ("paragraph", "list_item", "caption"):
        return False
    if prev.source != nxt.source:
        return False
    a, b = prev.bbox, nxt.bbox
    return (
        -0.35 * size <= b[1] - a[3] <= 0.58 * size
        and abs(a[0] - b[0]) <= (2 if prev.type == "list_item" else 0.95) * size
        and not (str(prev.content).endswith((".", "!", "?")) and b[1] - a[3] > 0.34 * size)
    )


class ReadingOrder:
    def order(self, elements: list[Element], page: Page) -> list[Element]:
        return _ordered(elements, page.width * 0.026)

    def blocks(self, words: list[Word], page: Page) -> list[Element]:
        if not words:
            return []
        lines = [g for line in rows(words) for g in split_line(line)]
        sizes = [float(np.median([w.size for w in line])) for line in lines]
        body = max(1.0, float(np.median(sizes)))
        if page.unit == "pt" and all(w.confidence is None for w in words):
            body = min(body, 12.0)
        big = sorted({round(s, 1) for s in sizes if s >= body * 1.24}, reverse=True)
        line_words = {}
        out = []
        for idx, (tokens, size) in enumerate(zip(lines, sizes)):
            value = " ".join(w.text for w in tokens)
            kind, level = "paragraph", None
            if CAPTION.match(value):
                kind = "caption"
            elif len(value) < 160 and (
                size >= body * 1.24
                or (all(t.bold for t in tokens) and len(value) < 85 and size >= body)
            ):
                kind = "heading"
                section = SECTION.match(value)
                level = (
                    section[1].count(".") + 1
                    if section
                    else big.index(round(size, 1)) + 1
                    if round(size, 1) in big
                    else len(big) + 1
                )
            elif LIST.match(value):
                kind, level = "list_item", 1
            e = Element(
                id=str(idx),
                type=kind,
                level=level,
                source=source(tokens),
                page=page.number,
                bbox=union([t.box for t in tokens]),
                content=value,
            )
            if kind == "heading" and e.source == "native" and not SECTION.match(value):
                e._heading_size = round(size, 1)
            line_words[e.id] = tokens
            out.append(e)

        merged = []
        for e in self.order(out, page):
            if merged and _continues(merged[-1], e, body):
                prev = merged[-1]
                prev.bbox = union([prev.bbox, e.bbox])
                prev.content = f"{prev.content} {e.content}"
                line_words[prev.id].extend(line_words[e.id])
            else:
                merged.append(e)
        for e in merged:
            e.quality = quality(line_words[e.id])
        return merged


def _link_captions(doc: Document):
    assets = {a.id: a for a in doc.assets}
    for number, group in groupby(doc.elements, key=lambda e: e.page):
        items = list(group)
        page = doc.pages[number - 1]
        targets = [(i, e) for i, e in enumerate(items) if e.type in ("figure", "table")]
        for i, caption in enumerate(items):
            if caption.type != "caption":
                continue
            name = str(caption.content).lower()
            want = (
                "table" if name.startswith("table") else "figure" if CAPTION.match(name) else None
            )
            a = caption.bbox
            choices = []
            for j, target in targets:
                if target.caption_id or (want and target.type != want):
                    continue
                b = target.bbox
                gap = max(a[1] - b[3], b[1] - a[3], 0)
                if gap > 0.10 * page.height or min(a[2], b[2]) <= max(a[0], b[0]):
                    continue
                choices.append((gap, abs(i - j), j, target))
            if not choices:
                caption.quality.flags.append("unmatched_caption")
                continue
            choices.sort()
            if len(choices) > 1 and choices[0][0] == choices[1][0]:
                caption.quality.flags.append("ambiguous_caption")
                continue
            target = choices[0][-1]
            caption.target_id = target.id
            target.caption_id = caption.id
            if target.asset_id:
                asset = assets[target.asset_id]
                if not asset.alt_text:
                    asset.alt_text = str(caption.content)


def finish(doc: Document) -> Document:
    stack = []
    current_list = None
    # A smaller heading can occur on a page with no top-level heading.
    sizes = sorted({e._heading_size for e in doc.elements if e._heading_size}, reverse=True)
    levels = {size: i for i, size in enumerate(sizes, 1)}
    for i, e in enumerate(doc.elements, 1):
        e.id = f"e{i}"
        rounded = tuple(round(float(x), 3) for x in e.bbox)
        if rounded[0] < rounded[2] and rounded[1] < rounded[3]:
            e.bbox = rounded
        if e._heading_size is not None:
            e.level = levels[e._heading_size]
            e._heading_size = None
        if e.type == "heading":
            while stack and stack[-1].level >= e.level:
                stack.pop()
        e.parent_section = stack[-1].id if stack else None
        if e.type == "heading":
            stack.append(e)
        if e.type == "list_item":
            current_list = e.list_id or current_list or f"list-{i}"
            e.list_id = current_list
        else:
            current_list = None
    _link_captions(doc)
    lookup = {a.id: a for a in doc.assets}
    for e in doc.elements:
        if e.type == "figure":
            asset = lookup[e.asset_id]
            if not asset.alt_text and not e.content:
                e.quality.flags.append("no_descriptive_text")
            asset.alt_text = asset.alt_text or (
                f"Visible text: {e.content}" if e.content else f"Figure on page {e.page}"
            )
            if not e.content:
                e.content = asset.alt_text
    return doc
