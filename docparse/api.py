"""Multipart HTTP boundary. Keep inference and document decoding off the event loop."""

from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from .core import MAX_BYTES, ParseError, limit
from .schema import Document, ErrorResponse
from .worker import Worker

MAX_REQUEST = MAX_BYTES + 64 * 1024


def failure(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


class UploadLimit:
    """Cap the multipart stream, including transfers with no Content-Length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        raw = dict(scope["headers"]).get(b"content-length")
        if raw is not None and (not raw.isdigit() or len(raw) > 16 or int(raw) > MAX_REQUEST):
            reply = failure(413, "limit_exceeded", "Request exceeds maximum upload size.")
            return await reply(scope, receive, send)
        seen = 0

        async def bounded():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > MAX_REQUEST:
                # Starlette closes outstanding multipart temporary files on this exception.
                scope["upload_too_large"] = True
                raise MultiPartException("Upload too large.")
            return message

        return await self.app(scope, bounded, send)


@asynccontextmanager
async def lifespan(app):
    app.state.worker = Worker()
    try:
        yield
    finally:
        app.state.worker.close()


app = FastAPI(title="Document parser", version="1.0.0", lifespan=lifespan)
app.add_middleware(UploadLimit)


@app.exception_handler(ParseError)
async def parse_error(request: Request, exc: ParseError):
    return failure(exc.status, exc.code, str(exc))


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return failure(422, "invalid_upload", "Supply a multipart file field named 'file'.")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    if request.scope.get("upload_too_large"):
        return failure(413, "limit_exceeded", "Request exceeds maximum upload size.")
    return failure(exc.status_code, "invalid_request", str(exc.detail))


@app.post(
    "/parse",
    response_model=Document,
    responses={s: {"model": ErrorResponse} for s in (400, 413, 415, 422, 500, 503, 504)},
)
async def parse(request: Request, file: Annotated[UploadFile, File()]):
    form = await request.form()
    if len(form.getlist("file")) != 1 or len(form) != 1:
        raise ParseError("invalid_upload", "Upload exactly one file per request.")
    data = await file.read(MAX_BYTES + 1)
    limit(len(data) > MAX_BYTES, "25 MiB input")
    result = await run_in_threadpool(request.app.state.worker.run, data, file.filename or "")
    # Already validated and serialized by the child, including the asset bytes.
    return Response(result, media_type="application/json")
