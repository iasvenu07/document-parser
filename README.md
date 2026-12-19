<h1 align="center">📄 Document Parser</h1>

<p align="center">
  <a href="https://iasvenu07.github.io/document-parser/"><img src="docs/badge-live-demo.svg" width="190" height="44" alt="Live Demo — Open DocParse"></a>
</p>

<p align="center">
  <a href="pyproject.toml"><img src="docs/badge-python.svg" width="158" height="32" alt="Python 3.11–3.13"></a>
  <a href="#start-the-api"><img src="docs/badge-fastapi.svg" width="98" height="32" alt="FastAPI"></a>
  <a href="#how-it-works"><img src="docs/badge-ocr.svg" width="112" height="32" alt="Local OCR"></a>
  <a href="#read-the-result"><img src="docs/badge-schema.svg" width="120" height="32" alt="JSON schema 1.0"></a>
</p>

<p align="center">
  Turn PDFs, DOCX files, PNGs and JPEGs into structured JSON.<br>
  Trace each paragraph, table and figure back to the page.
</p>

<p align="center">
  <a href="#run">🚀 Quick start</a> ·
  <a href="#how-it-works">⚙️ Workflow</a> ·
  <a href="#design-principles">🧭 Principles</a> ·
  <a href="#from-one-page-to-seven-elements">🔍 Example</a> ·
  <a href="#sample-json">🧾 JSON</a>
</p>

## Live demo

[Open DocParse in your browser ↗](https://iasvenu07.github.io/document-parser/) and select the green table box `e3` in `illustrated.pdf` to see its cells and linked caption. Switch to **JSON** to inspect the result or choose **Download JSON** to save it.

<table>
  <thead>
    <tr>
      <th width="50%">Page layout and table</th>
      <th width="50%">Figures and captions</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="center">
        <a href="docs/demo-illustrated.jpg"><img src="docs/demo-illustrated.jpg" width="100%" alt="DocParse shows all seven labeled boxes on the sales report next to the extracted heading, table and first chart."></a>
      </td>
      <td width="50%" align="center">
        <a href="docs/demo-figures.jpg"><img src="docs/demo-figures.jpg" width="100%" alt="DocParse shows the two charts beside the original page with captions for distribution of orders and quarterly trend."></a>
      </td>
    </tr>
  </tbody>
</table>

The eight **Samples** show saved results from the Python parser. **Choose file** processes your own document locally in the browser using PDF.js, Tesseract.js and a DOCX reader. Results can differ from the [Python API and CLI](#run).

## How it works

Upload one file through FastAPI or point the CLI at a folder. Both use the [same parser](docparse/pipeline.py). It checks the file signature and size, then chooses the extraction methods each page needs.

<p align="center">
  <a href="docs/architecture.svg"><img src="docs/architecture.svg" width="100%" alt="FastAPI and the CLI send files to a shared parser. After validation, it combines native text, local OCR, tables and figures as needed, restores reading order, links captions and returns structured JSON with assets and quality flags."></a>
  <br>
  <a href="docs/architecture.svg">Open the full-size architecture diagram ↗</a>
</p>

**One page can use several paths.** In the [mixed PDF](tests/samples/mixed.pdf), the parser reads *Dispatch* directly from the PDF, runs OCR on the embedded receipt and links the receipt to its caption. The [result](examples/sample-json/mixed.pdf.json) keeps “Invoice number 2048” with the image it came from.

## Design principles

| Principle | How it shapes the output |
| --- | --- |
| 📍 **Trace every element** | Use `page` and `bbox` to find the source. DOCX also includes an XML `anchor` and marks estimated positions. |
| 🧩 **Preserve relationships** | Headings own their sections, merged cells retain their spans, and captions link back to figures and tables. |
| 🔎 **Prefer native text** | When OCR overlaps a searchable text layer, keep the native words to avoid duplicates. |
| 🚩 **Make uncertainty visible** | OCR scores, table coverage and review flags help you decide which regions to check. Failed regions can appear as `unparsed`. |
| 🏠 **Process files locally** | RapidOCR runs its bundled models on the CPU with ONNX Runtime. No cloud OCR account or API key is required. |
| 🔧 **Keep engines replaceable** | [Interfaces](docparse/core.py) separate text, OCR, tables, figures and layout from the API and CLI. |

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

[Toggle the annotations in the layered PDF](examples/illustrated-page-1-overlay.pdf) · [Explore all eight examples](examples/README.md)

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

Use 64-bit CPython 3.11–3.13. The examples were tested on Windows with Python 3.12. From the repository root, create a virtual environment with `python -m venv .venv`.

| Shell | Activate the environment |
| --- | --- |
| Windows PowerShell | `.\.venv\Scripts\Activate.ps1` |
| Linux or macOS | `source .venv/bin/activate` |

### Install and parse the samples

```sh
python -m pip install ".[test]"
docparse tests/samples --output results
```

Open `results/illustrated.pdf.json` and compare it with the [visual example](#from-one-page-to-seven-elements). The first image loads RapidOCR’s bundled ONNX models. For runtime dependencies alone, install with `python -m pip install .`.

<details>
<summary>How the folder command handles files and failures</summary>

The CLI descends into subfolders, skips unsupported extensions and symlinks, and writes one UTF-8 JSON file per input. It atomically replaces successful outputs, reports failures to stderr, continues, and exits with status 1 if any file failed. Prior outputs for failed files stay unchanged.

</details>

### Start the API

```sh
python -m uvicorn docparse.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, send a single multipart field named `file`. Use `curl.exe` in Windows PowerShell.

```sh
curl -F "file=@tests/samples/illustrated.pdf" http://127.0.0.1:8000/parse -o result.json
```

Explore the running service in [Swagger UI](http://127.0.0.1:8000/docs) or view its [OpenAPI schema](http://127.0.0.1:8000/openapi.json).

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

> [!IMPORTANT]
> A partial extraction can return HTTP 200. Check `warnings`, `quality.flags` and any `unparsed` elements before relying on the result.

- **OCR confidence** is the mean recognition score from 0 to 1. Any token below 0.75 triggers `low_ocr_confidence`. A null score means no recognized tokens contributed.
- **Table coverage** is the fraction of populated origin cells. A value of 1.0 means every origin cell has content. A full table can still contain recognition errors.

## Choices and assumptions

<details>
<summary>📐 How layout, OCR and table detection work, and where they can fail</summary>

- **PDF and layout.** pdfplumber supplies positioned words and ruled cells. PDFium renders pages on demand. OpenCV locates raster grids and illustrations. Recursive whitespace cuts assume horizontal, left-to-right columns. Heading ranks use typography and section numbering. Very tight gutters, rotated text and overlapping content may need review.
- **Scans.** RapidOCR runs locally on CPU for scans and image regions. Native text wins on overlap. A bitmap covering at least 72% of the page is treated as the scan itself. The threshold drops to 50% for a lone image with no native text to accommodate print margins. Handwriting, skew and poor contrast can reduce accuracy.
- **DOCX.** python-docx reads the main body in XML order, retaining paragraph styles, manual page breaks, tables and drawings. `anchor` is the XPath in `word/document.xml`. The file is reflowable. Page and box estimates use section dimensions, margins and approximate line heights. They carry `estimated_flow` and `estimated_geometry`. Headers, footers, comments and tracked deletions are outside the body pass. Use a PDF export when exact rendered positions matter.
- **Tables.** NumPy measures geometry and coverage. Pandas preserves cell strings, including leading zeros. Borderless detection requires at least three aligned rows and numeric evidence in two rows. Irregular or text-only borderless tables can remain text. Tables are page-local.
- **Visuals.** PDF and scan assets are rendered PNG crops. DOCX images are normalized to PNG. Native Word charts retain their chart XML and cached title text. Nearby numbered captions and Word caption styles supply links. Descriptions use author alt text, captions or visible labels. A generic fallback is flagged. Chart values are not inferred from bar heights.

</details>

## Operations and extension

<details>
<summary>🛡️ Resource limits and API errors</summary>

The service keeps no document store. Multipart uploads may spool to temporary files during a request. Each Uvicorn process reuses one isolated parser child. Size worker count to the available CPU and memory, and apply OS resource limits for untrusted inputs.

| Budget | Limit |
| --- | --- |
| File size and page count | 25 MiB and 100 pages |
| Image decoding | 24 million pixels per image, 300 million per document |
| Extracted assets | 40 MiB per document before Base64 encoding |
| Table size | 50,000 cells per table |
| Expanded DOCX data | 100 MiB |
| API and CLI processing time | 120 seconds per file |

See [core.py](docparse/core.py) and [worker.py](docparse/worker.py) for the limits.

Errors follow this format.

```json
{"error":{"code":"encrypted_file","message":"Remove PDF encryption before parsing."}}
```

| HTTP status | Meaning |
| --- | --- |
| 413 | Input or processing limit exceeded |
| 415 | Unsupported document type |
| 422 | Empty, malformed or encrypted document |
| 500 | Unexpected processing failure |
| 503 | Worker busy or unavailable |
| 504 | Processing timeout |

</details>

<details>
<summary>🔌 Replace an extraction engine</summary>

Implement a protocol from [core.py](docparse/core.py) and pass your adapter to [Engines](docparse/processing.py). For example, an OCR adapter implements `read(raster)` and returns `Word` objects in the coordinate space of `raster.box`.

```python
from docparse.pipeline import Parser
from docparse.processing import Engines

def parse_with_ocr(data, filename, recognizer):
    parser = Parser(Engines(ocr=recognizer))
    return parser.parse(data, filename)
```

The API and CLI create their parser in [worker.py](docparse/worker.py).

</details>

### 🧪 Test the parser

```sh
python -m pytest -q
```

[Extraction tests](tests/test_extraction.py) exercise live OCR and engine substitution. [Geometry tests](tests/test_geometry.py) check source mapping. [Service tests](tests/test_service.py) cover HTTP errors and batch behavior.

Use `python tests/make_samples.py` to regenerate the fixtures. The [example guide](examples/README.md) explains how to reproduce the JSON outputs and annotated page.
