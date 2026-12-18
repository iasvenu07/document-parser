import io
import json
from zipfile import ZipFile

import httpx
import pytest
from pypdf import PdfWriter

from docparse.api import MAX_REQUEST, app
from docparse.cli import main
from docparse.core import ParseError
from docparse.schema import Document
from docparse.worker import Worker


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def client(anyio_backend):
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c,
    ):
        yield c


@pytest.mark.parametrize(
    ("name", "data", "status", "code"),
    [
        ("empty.pdf", b"", 422, "empty_file"),
        ("file.txt", b"unsupported", 415, "unsupported_format"),
        ("wrong.pdf", b"<html>", 422, "invalid_header"),
        ("bad.pdf", b"%PDF-1.4\n%%EOF", 422, "malformed_pdf"),
        ("bad.pdf", b"%PDF-1.4\n", 422, "malformed_pdf"),
        ("bad.docx", b"PK\x03\x04broken", 422, "malformed_docx"),
        ("bad.jpg", b"\xff\xd8\xffbroken", 422, "malformed_image"),
        ("bad.png", b"\x89PNG\r\n\x1a\nmissing", 422, "malformed_image"),
    ],
)
@pytest.mark.anyio
async def test_api_validation(client, name, data, status, code):
    response = await client.post("/parse", files={"file": (name, data)})
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert "Traceback" not in response.text


@pytest.mark.anyio
async def test_encrypted_file(client):
    stream = io.BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=612, height=792)
    pdf.encrypt("locked")
    pdf.write(stream)
    r = await client.post("/parse", files={"file": ("encrypted.pdf", stream.getvalue())})
    assert r.status_code == 422 and r.json()["error"]["code"] == "encrypted_file"


@pytest.mark.anyio
async def test_unknown_zip(client):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("text.txt", "some text")
    r = await client.post("/parse", files={"file": ("archive.zip", stream.getvalue())})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_format"


@pytest.mark.anyio
async def test_request_limits(client):
    r = await client.post("/parse", content=b"", headers={"content-length": str(MAX_REQUEST + 1)})
    assert r.status_code == 413 and r.json()["error"]["code"] == "limit_exceeded"
    r = await client.post("/parse", data={"not_file": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_upload"
    r = await client.post("/parse", files=[("file", ("a.pdf", b"a")), ("file", ("b.pdf", b"b"))])
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_upload"


@pytest.mark.parametrize(
    "name", ["native.pdf", "report.docx", "invoice.jpg", "grid.png", "scanned.pdf"]
)
@pytest.mark.anyio
async def test_post_and_response_contract(client, samples, name):
    r = await client.post(
        "/parse", files={"file": (name, (samples / name).read_bytes(), "application/octet-stream")}
    )
    assert r.status_code == 200, r.text[:400]
    doc = Document.model_validate_json(r.content)
    assert doc.schema_version == "1.0" and doc.elements
    assert doc.format == {"jpg": "jpeg"}.get(name.split(".")[-1], name.split(".")[-1])


def test_cli_continues_on_bad_file(samples, tmp_path, capsys):
    source = tmp_path / "input"
    output = tmp_path / "output"
    (source / "sub").mkdir(parents=True)
    (source / "bad.pdf").write_bytes(b"%PDF-1.4")
    (source / "sub" / "a.PDF").write_bytes((samples / "native.pdf").read_bytes())
    (source / "ignored.txt").write_text("ignore", encoding="utf-8")
    assert main([str(source), "--output", str(output)]) == 1
    assert "malformed_pdf" in capsys.readouterr().err
    files = [p for p in output.rglob("*") if p.is_file()]
    assert files == [output / "sub" / "a.PDF.json"]
    assert json.loads(files[0].read_bytes())["elements"][0]["content"] == "Operations"


def test_busy_and_deadline(samples):
    worker = Worker(timeout=0)
    try:
        with worker.lock, pytest.raises(ParseError, match="busy"):
            worker.run(b"", "")
        with pytest.raises(ParseError, match="time limit"):
            worker.run((samples / "native.pdf").read_bytes(), "x.pdf")
        assert worker.process is None
    finally:
        worker.close()
