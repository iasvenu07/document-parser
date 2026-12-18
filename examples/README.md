# Sample extractions

These eight synthetic documents exercise the native, OCR and mixed-content paths. Each result uses schema version 1.0 and includes its assets inline.

| Input | What to inspect | JSON |
| --- | --- | --- |
| [Native PDF](../tests/samples/native.pdf) | Heading hierarchy, list items and a section across pages | [Result](sample-json/native.pdf.json) |
| [Scanned PDF](../tests/samples/scanned.pdf) | OCR confidence and the invoice number 2048 | [Result](sample-json/scanned.pdf.json) |
| [Two columns](../tests/samples/columns.pdf) | Reading down the left column first | [Result](sample-json/columns.pdf.json) |
| [Illustrated PDF](../tests/samples/illustrated.pdf) | One ruled table, two charts and three captions | [Result](sample-json/illustrated.pdf.json) |
| [Mixed PDF](../tests/samples/mixed.pdf) | Native heading and OCR inside the receipt | [Result](sample-json/mixed.pdf.json) |
| [Word report](../tests/samples/report.docx) | Merged header, image, list and estimated geometry | [Result](sample-json/report.docx.json) |
| [Grid image](../tests/samples/grid.png) | OCR values inside ruled cells | [Result](sample-json/grid.png.json) |
| [Scanned JPEG](../tests/samples/invoice.jpg) | Pixel coordinates and OCR scores | [Result](sample-json/invoice.jpg.json) |

## Check the illustrated page

The dashed arrows link each caption to its target. Caption `e2` points to table `e3`, `e5` points to the [raster chart](illustrated-figures/figure-1-distribution-of-orders.png) and `e7` points to the [vector chart](illustrated-figures/figure-2-quarterly-trend.png). The vector chart boundary carries the `inferred_figure` flag.

Open the [layered PDF](illustrated-page-1-overlay.pdf) in a viewer with layer controls to toggle the annotations.

![Page 1 with all seven extracted boxes and three caption links](illustrated-page-1-overlay.png)

## Reproduce the examples

Install the [test dependencies](../README.md#run) and run these commands from the repository root. The first command starts a temporary loopback server and checks three uploads. The validator checks every page, box, asset and caption link before writing formatted JSON and rebuilding the sample archive.

```sh
python tools/check_install.py
docparse tests/samples --output results
python tools/validate_samples.py
python tools/overlay_page.py
```

The overlay script is specific to the illustrated fixture. It writes the PDF and verifies the original text and box positions. To render the PNG preview, install Poppler and run `pdftoppm -singlefile -r 180 -png examples/illustrated-page-1-overlay.pdf examples/illustrated-page-1-overlay`.

The [parser ZIP](../downloads/document-parser.zip) contains the original standalone source, tests and fixtures. The [JSON ZIP](../downloads/sample-json.zip) contains all eight results.
