# Document parser

Extract text, tables and figures from PDFs, DOCX files, PNGs and JPEGs. The FastAPI service and command-line tool run locally and return the same JSON, with page coordinates, reading order and quality flags.

[Run the parser](#run) · [Sample JSON](#sample-json) · [All eight examples](examples/README.md) · [Output schema](#read-the-result)

## From one page to seven elements

The [regional sales PDF](tests/samples/illustrated.pdf) contains a heading, a table, two charts and three captions. The boxes show the bounds of each element. Dashed arrows connect captions to their targets. For example, caption `e2` points to table `e3`.

<table>
  <thead>
    <tr>
      <th align="center">Annotated page</th>
      <th align="center">Extracted figures</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td align="center" width="60%" rowspan="2">
        <a href="examples/illustrated-page-1-overlay.png"><img src="examples/illustrated-page-1-overlay.png" width="450" alt="Regional sales page with boxes e1 through e7. Arrows link e2 to e3, e5 to e4 and e7 to e6."></a>
      </td>
      <td align="center" width="40%">
        <a href="examples/illustrated-figures/figure-1-distribution-of-orders.png"><img src="examples/illustrated-figures/figure-1-distribution-of-orders.png" width="260" alt="Four teal bars on a pale blue background, extracted from the embedded image."></a>
        <br><strong>Figure 1. Distribution of orders</strong>
        <br>Raster image <code>e4</code> · Caption <code>e5</code>
      </td>
    </tr>
    <tr>
      <td align="center">
        <a href="examples/illustrated-figures/figure-2-quarterly-trend.png"><img src="examples/illustrated-figures/figure-2-quarterly-trend.png" width="220" alt="Four blue bars extracted from the PDF’s vector drawing."></a>
        <br><strong>Figure 2. Quarterly trend</strong>
        <br>Vector chart <code>e6</code> · Caption <code>e7</code>
      </td>
    </tr>
  </tbody>
</table>

[Open the layered PDF](examples/illustrated-page-1-overlay.pdf) to toggle the annotations in a PDF viewer with layer controls.

## Sample JSON

This excerpt from the [full response](examples/sample-json/illustrated.pdf.json) shows how to recover table rows and trace a figure to its caption. The parser grouped the four blue bars into one figure, so it flagged the inferred boundary for review.

```json
{
  "schema_version": "1.0",
  "format": "pdf",
  "elements": [
    {
      "id": "e3",
      "type": "table",
      "page": 1,
      "bbox": [60, 110, 440, 242],
      "caption_id": "e2",
      "content": {
        "rows": [
          ["Region", "Orders"],
          ["East", "123"],
          ["West", "456"]
        ]
      },
      "quality": {"table_method": "pdf_grid", "filled_fraction": 1.0, "flags": []}
    },
    {
      "id": "e6",
      "type": "figure",
      "page": 1,
      "bbox": [64.5, 474.5, 211.5, 570.5],
      "source": "vector",
      "asset_id": "a2",
      "caption_id": "e7",
      "quality": {"flags": ["inferred_figure"]}
    },
    {
      "id": "e7",
      "type": "caption",
      "content": "Figure 2. Quarterly trend",
      "target_id": "e6"
    }
  ],
  "assets": [
    {"id": "a2", "media_type": "image/png", "alt_text": "Figure 2. Quarterly trend"}
  ]
}
```

The full response includes both PNGs in `assets[].data_base64`. Match each figure’s `asset_id` to the corresponding asset’s `id` to decode its image.

<details>
<summary>See OCR output from a scanned invoice</summary>

The [scanned PDF](tests/samples/scanned.pdf) has no text layer. This paragraph from its [OCR result](examples/sample-json/scanned.pdf.json) includes the location and recognition score. Element IDs are local to each document.

```json
{
  "id": "e2",
  "type": "paragraph",
  "content": "Invoice number 2048",
  "page": 1,
  "bbox": [67.42, 165.726, 277.66, 192.742],
  "source": "ocr",
  "parent_section": "e1",
  "quality": {"ocr_confidence": 0.9986, "flags": []}
}
```

</details>

## Run

Use 64-bit CPython 3.11–3.13. The tested environment used Python 3.12 on Windows. Start in this directory.

Create a virtual environment with `python -m venv .venv`. Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on Linux and macOS.

```sh
python -m pip install ".[test]"
python -m pytest -q
python -m uvicorn docparse.api:app --host 127.0.0.1 --port 8000
```

For runtime dependencies alone, use `python -m pip install .`. RapidOCR includes the default ONNX models. No OCR executable, Office installation or API key is required. The first image request loads the models into memory.

Send a single multipart field named `file`. Use `curl.exe` in Windows PowerShell. See [the running API contract](http://127.0.0.1:8000/openapi.json) for the full schema.

```sh
curl -F "file=@tests/samples/illustrated.pdf" http://127.0.0.1:8000/parse -o result.json
```

To process a folder without starting the server, activate the environment and run

```sh
docparse tests/samples --output results
```

The command descends into subfolders, skips unsupported extensions and symlinks, and writes UTF-8 files such as `results/report.docx.json`. It atomically replaces successful outputs, reports failures to stderr, continues, and exits with status 1 if any file failed. Prior outputs for failed files stay unchanged.

## Read the result

[The response models](docparse/schema.py) define schema version `1.0`. The root fields are `schema_version`, `format`, `pages`, `elements`, `assets` and `warnings`.

| Field | Meaning |
| --- | --- |
| `pages` | One-based page numbers with width, height, unit and geometry provenance. |
| `elements` | Reading order. Each has a document-local `id`, `type`, `content`, `source`, `page`, `bbox`, nullable `parent_section`, and `quality`. |
| `bbox` | `[left, top, right, bottom]` from the visible top left, increasing right and down. PDF and DOCX use points. EXIF-oriented images use pixels. |
| `heading`, `paragraph`, `list_item` | String content. Heading and list levels start at 1. `parent_section` references a heading ID. Consecutive items share a `list_id`. |
| `table` | `content.rows` is a rectangular array of strings. Empty cells are `""`. Covered or missing positions are `null`. `spans` gives zero-based row and column origins plus row and column counts. `unassigned_text` preserves unmatched tokens. |
| `figure`, `caption` | Follow `asset_id` into `assets` and `caption_id` to a caption. Captions link back by `target_id`. Each asset has `media_type`, `data_base64` and `alt_text`. |
| `unparsed` | Inspect the bounding box and `quality.flags` for missing or unreliable content. |

OCR confidence is the mean recognition score in [0, 1]. Any token below 0.75 triggers `low_ocr_confidence`. A null score means no recognized tokens contributed. Table quality reports the extraction method and fraction of populated origin cells. This measures completeness. It does not estimate correctness. Review flags for inferred grids, ambiguous assignments, sparse tables, failed detectors and unmatched captions. A partial extraction can return HTTP 200.

## Choices and assumptions

- **PDF and layout.** pdfplumber supplies positioned words and ruled cells. PDFium renders pages on demand. OpenCV locates raster grids and illustrations. Recursive whitespace cuts assume horizontal, left-to-right columns. Heading ranks use typography and section numbering. Very tight gutters, rotated text and overlapping content may need review.
- **Scans.** RapidOCR runs locally on CPU for scans and image regions. Native text wins on overlap. A bitmap covering at least 72% of the page is treated as the scan itself. The threshold drops to 50% for a lone image with no native text to accommodate print margins. Handwriting, skew and poor contrast can reduce accuracy.
- **DOCX.** python-docx reads the main body in XML order, retaining paragraph styles, manual page breaks, tables and drawings. `anchor` is the XPath in `word/document.xml`. The file is reflowable. Page and box estimates use section dimensions, margins and approximate line heights. They carry `estimated_flow` and `estimated_geometry`. Headers, footers, comments and tracked deletions are outside the body pass. Use a PDF export when exact rendered positions matter.
- **Tables.** NumPy measures geometry and coverage. Pandas preserves cell strings, including leading zeros. Borderless detection requires at least three aligned rows and numeric evidence in two rows. Irregular or text-only borderless tables can remain text. Tables are page-local.
- **Visuals.** PDF and scan assets are rendered PNG crops. DOCX images are normalized to PNG. Native Word charts retain their chart XML and cached title text. Nearby numbered captions and Word caption styles supply links. Descriptions use author alt text, captions or visible labels. A generic fallback is flagged. Chart values are not inferred from bar heights.

## Operations and extension

Errors use `{"error":{"code":"encrypted_file","message":"Remove PDF encryption before parsing."}}`. Expect 413 for limits, 415 for unsupported types and 422 for malformed, empty or encrypted inputs. File signatures control routing. Unavailable or busy workers return 503, timeouts 504 and unexpected failures 500.

The service keeps no document store. Multipart uploads may spool to temporary files for the duration of a request. Each Uvicorn process runs one isolated parser child, reused across requests. Size worker count to available CPU and memory. The API and CLI apply a 120-second processing timeout per file. Limits include 25 MiB per input, 100 pages, 24 million pixels per image, 300 million decoded pixels per document, 50,000 cells per table, 40 MiB of decoded assets and 100 MiB of expanded DOCX data. See [core.py](docparse/core.py) for budgets. Run with OS memory and CPU limits for untrusted inputs.

Implement a protocol in [core.py](docparse/core.py) and inject the adapter through [Engines](docparse/processing.py). For example, a replacement recognizer implements `read(raster)` and returns `Word` instances in the coordinate space of `raster.box`. The library entry point is `Parser(Engines(ocr=my_recognizer)).parse(data, filename)` from [pipeline.py](docparse/pipeline.py). The worker creates its parser in [worker.py](docparse/worker.py).

Run `python tests/make_samples.py` to regenerate the eight fixtures. [Extraction tests](tests/test_extraction.py) cover live OCR and engine substitution. [Geometry tests](tests/test_geometry.py) and [service tests](tests/test_service.py) cover source mapping, errors and batch behavior.

See the [example guide](examples/README.md) to verify an installed service, inspect captions or regenerate the sample outputs.
