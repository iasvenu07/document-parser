import base64
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from docparse.schema import Document

samples = Path("tests/samples")
raw = Path("results")
dest = Path("examples/sample-json")
archive = Path("downloads/sample-json.zip")
expected = {p.name + ".json" for p in samples.iterdir() if p.is_file()}
assert len(expected) == 8 and expected == {p.name for p in raw.iterdir()}
dest.mkdir(exist_ok=True)
for filename in sorted(expected):
    content = (raw / filename).read_bytes()
    doc = Document.model_validate_json(content)
    data = json.loads(content)
    elements = {e.id: e for e in doc.elements}
    assets = {a.id: a for a in doc.assets}
    assert len(elements) == len(doc.elements) and len(elements) > 0
    assert len(assets) == len(doc.assets)
    assert set(assets) == {e.asset_id for e in doc.elements if e.asset_id}
    for e in doc.elements:
        p = doc.pages[e.page - 1]
        assert p.number == e.page
        x, y, r, b = e.bbox
        assert 0 <= x < r <= p.width + 0.001 and 0 <= y < b <= p.height + 0.001
        if e.parent_section:
            assert elements[e.parent_section].type == "heading"
        if e.caption_id:
            assert elements[e.caption_id].target_id == e.id
        if e.target_id:
            assert elements[e.target_id].caption_id == e.id
    for a in assets.values():
        decoded = base64.b64decode(a.data_base64, validate=True)
        if a.media_type == "image/png":
            with Image.open(BytesIO(decoded)) as img:
                assert img.format == "PNG"
                img.verify()
    print(
        filename,
        len(doc.pages),
        dict(Counter(e.type for e in doc.elements)),
        len(assets),
        doc.warnings,
    )
    result = dest / filename
    result.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    assert json.loads(result.read_bytes()) == data
    if filename in {"scanned.pdf.json", "illustrated.pdf.json", "report.docx.json"}:

        def preview(obj):
            if isinstance(obj, dict):
                return {
                    k: preview(v) for k, v in obj.items() if v is not None and k != "data_base64"
                }
            if isinstance(obj, list):
                return list(map(preview, obj))
            return obj

        print(json.dumps(preview(data), ensure_ascii=False))
with ZipFile(archive, "w", ZIP_DEFLATED) as z:
    for name in sorted(expected):
        z.write(dest / name, name)
with ZipFile(archive) as z:
    assert z.testzip() is None and set(z.namelist()) == expected
    assert all(z.read(name) == (dest / name).read_bytes() for name in expected)
    print("Verified", len(z.namelist()), "files in", archive)
