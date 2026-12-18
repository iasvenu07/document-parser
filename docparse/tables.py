"""Grid reconstruction and conservative alignment detection for borderless tables."""

from __future__ import annotations

import re
from bisect import bisect_right
from itertools import pairwise

import cv2
import numpy as np
import pandas as pd

from .core import MAX_CELLS, Grid, Raster, Word, area, inside, intersect, limit, map_box, union
from .layout import join_words, rows, split_line
from .schema import Element, Quality, Span, Table
from .text import quality, source


def table_data(values: list[list[str | None]], spans: list[Span], q: Quality) -> Table:
    """Avoid numeric coercion of identifiers, currencies, leading zeros or blanks."""
    limit(len(values) * max(map(len, values), default=0) > MAX_CELLS, "table cells")
    frame = pd.DataFrame(values, dtype=object)
    present = frame.notna().to_numpy()
    filled = frame.fillna("").ne("").to_numpy()
    q.filled_fraction = round(float(filled.sum() / max(1, present.sum())), 4)
    if q.filled_fraction < 0.5:
        q.flags.append("sparse_table")
    return Table(rows=frame.where(frame.notna(), None).values.tolist(), spans=spans)


def extract_grid(g: Grid, words: list[Word], page: int) -> Element:
    included = [w for w in words if inside(w.box, g.box)]
    q = quality(included)
    q.table_method = g.method
    q.flags.extend(g.flags)
    # Build row/column indexes once. A covered coordinate points to its span origin.
    cells = [b for row in g.cells for b in row if b]
    xs = sorted({x for b in cells for x in (b[0], b[2])})
    ys = sorted({y for b in cells for y in (b[1], b[3])})
    limit((len(ys) - 1) * (len(xs) - 1) > MAX_CELLS, "table cells")
    values = [[None] * (len(xs) - 1) for _ in ys[:-1]]
    lookup, spans, contents, bounds = {}, [], {}, {}
    xi, yi = {x: i for i, x in enumerate(xs)}, {y: i for i, y in enumerate(ys)}
    for x0, y0, x1, y1 in cells:
        r, c = yi[y0], xi[x0]
        nr, nc = yi[y1] - r, xi[x1] - c
        if nr > 1 or nc > 1:
            spans.append(Span(row=r, column=c, row_span=nr, column_span=nc))
        for i in range(r, r + nr):
            for j in range(c, c + nc):
                lookup[i, j] = r, c
        contents[r, c] = []
        bounds[r, c] = (x0, y0, x1, y1)
    if len(lookup) != (len(xs) - 1) * (len(ys) - 1):
        q.flags.append("incomplete_grid")
    unmatched = []
    for w in included:
        x, y = (w.box[0] + w.box[2]) / 2, (w.box[1] + w.box[3]) / 2
        key = lookup.get((bisect_right(ys, y) - 1, bisect_right(xs, x) - 1))
        if key is None:
            unmatched.append(w.text)
        else:
            if (
                area(intersect(w.box, bounds[key])) < 0.75 * area(w.box)
                and "ambiguous_cell_text" not in q.flags
            ):
                q.flags.append("ambiguous_cell_text")
            contents[key].append(w)
    for (r, c), tokens in contents.items():
        values[r][c] = join_words(tokens)
    if unmatched:
        q.flags.append("unassigned_cell_text")
    data = table_data(values, spans, q)
    data.unassigned_text = unmatched
    return Element(
        id="",
        type="table",
        content=data,
        page=page,
        bbox=g.box,
        source=source(included)
        if included
        else ("raster" if g.method == "raster_grid" else "native"),
        quality=q,
    )


def _centers(mask: np.ndarray, offset: int) -> list[int]:
    indices = np.flatnonzero(mask)
    if not indices.size:
        return []
    return [
        int(np.rint(g.mean())) + offset
        for g in np.split(indices, np.where(np.diff(indices) > 2)[0] + 1)
    ]


def _grid(raster: Raster, xs: list[int], ys: list[int], h, v) -> Grid:
    """Union adjacent slots across missing internal rules, preserving rectangular spans."""
    n, m = len(ys) - 1, len(xs) - 1
    limit(n * m > MAX_CELLS, "table cells")
    parent = list(range(n * m))

    def root(k):
        while k != parent[k]:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for i in range(n):
        for j in range(m):
            k = i * m + j
            x, y = xs[j], ys[i]
            if i and np.mean(h[y - 2 : y + 3, x : xs[j + 1]].any(axis=0)) < 0.45:
                parent[root(k)] = root(k - m)
            if j and np.mean(v[y : ys[i + 1], x - 2 : x + 3].any(axis=1)) < 0.45:
                parent[root(k)] = root(k - 1)
    groups = {}
    for k in range(n * m):
        groups.setdefault(root(k), []).append(divmod(k, m))
    cells = [[None] * m for _ in range(n)]
    flags = ["inferred_grid"]

    def box(i, j, end_i, end_j):
        return map_box((xs[j], ys[i], xs[end_j], ys[end_i]), raster.pixels, raster.box)

    for positions in groups.values():
        i, j = min(positions)
        i2, j2 = max(r for r, c in positions) + 1, max(c for r, c in positions) + 1
        if (i2 - i) * (j2 - j) == len(positions) and j == min(c for r, c in positions):
            cells[i][j] = box(i, j, i2, j2)
        else:
            if "irregular_grid" not in flags:
                flags.append("irregular_grid")
            for r, c in positions:
                cells[r][c] = box(r, c, r + 1, c + 1)
    return Grid(box(0, 0, n, m), cells, "raster_grid", flags)


class Tables:
    def native(self, page) -> list[Grid]:
        limit(len(page.edges) > 5000, "PDF drawing edges")
        found = []
        for t in page.find_tables({"edge_min_length": 8}):
            if len(t.rows) >= 2 and len(t.columns) >= 2:
                limit(len(t.rows) * len(t.columns) > MAX_CELLS, "table cells")
                found.append(Grid(t.bbox, [row.cells for row in t.rows], "pdf_grid"))
        return found

    def raster(self, raster: Raster) -> list[Grid]:
        gray = cv2.cvtColor(np.asarray(raster.image), cv2.COLOR_RGB2GRAY)
        height, width = gray.shape
        if min(height, width) < 50:
            return []
        bw = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 11
        )

        def rules(x, y):
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (x, y))
            return cv2.morphologyEx(bw, cv2.MORPH_OPEN, kernel)

        h, v = rules(max(22, width // 28), 1), rules(1, max(20, height // 45))
        contours, _ = cv2.findContours(h | v, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        found = []
        for contour in contours:
            x, y, w, t = cv2.boundingRect(contour)
            if w < max(width * 0.10, 45) or t < 30:
                continue
            xs = _centers((v[y : y + t, x : x + w] > 0).mean(axis=0) > 0.35, x)
            ys = _centers((h[y : y + t, x : x + w] > 0).mean(axis=1) > 0.35, y)
            if len(xs) < 3 or len(ys) < 3 or min(np.diff(xs)) < 8 or min(np.diff(ys)) < 8:
                continue
            found.append(_grid(raster, xs, ys, h, v))
        return found

    def aligned(self, words: list[Word]) -> list[Grid]:
        lines = [split_line(line, 1.8) for line in rows(words)]
        found = []
        run = []

        def emit():
            if len(run) < 3:
                return
            boxes = [[union([w.box for w in g]) for g in line] for line in run]
            bounds = union([b for row in boxes for b in row])
            # Two prose columns are not a table. Require short numeric fields as evidence.
            numbers = sum(
                any(re.fullmatch(r"[$£€+-]?\d[\d,./:% -]*", join_words(g)) for g in row)
                for row in run
            )
            if numbers < 2 or any(len(join_words(g)) > 55 for line in run for g in line):
                return
            x0, y0, x1, y1 = bounds
            xs = (
                [x0]
                + [
                    (max(row[j][2] for row in boxes) + min(row[j + 1][0] for row in boxes)) / 2
                    for j in range(len(boxes[0]) - 1)
                ]
                + [x1]
            )
            ys = (
                [y0]
                + [
                    (max(b[3] for b in r1) + min(b[1] for b in r2)) / 2
                    for r1, r2 in pairwise(boxes)
                ]
                + [y1]
            )
            if min(np.diff(xs)) <= 0 or min(np.diff(ys)) <= 0:
                return
            cells = [[(a, y, b, z) for a, b in pairwise(xs)] for y, z in pairwise(ys)]
            found.append(Grid(bounds, cells, "alignment", ["inferred_borderless_table"]))

        for line in lines:
            if run:
                size = max(1, line[0][0].size)
                if (
                    len(line) != len(run[-1])
                    or line[0][0].box[1] - run[-1][0][0].box[3] > size * 2
                    or any(
                        abs(a[0].box[0] - b[0].box[0]) > 1.1 * size for a, b in zip(line, run[0])
                    )
                ):
                    emit()
                    run = []
            if len(line) >= 2:
                run.append(line)
        emit()
        return found
