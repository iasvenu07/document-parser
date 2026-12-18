"""Bound heavy native work to one isolated, reusable process per service worker."""

from __future__ import annotations

import logging
import multiprocessing as mp
from multiprocessing.connection import Connection
from threading import Lock

from .core import ParseError

log = logging.getLogger(__name__)


def _serve(channel: Connection):
    parser = None
    with channel:
        while True:
            try:
                job = channel.recv()
            except EOFError:
                return
            if job is None:
                return
            try:
                if parser is None:
                    from .pipeline import Parser

                    parser = Parser()
                channel.send((200, "", parser.parse(*job).model_dump_json().encode("utf-8")))
            except ParseError as error:
                channel.send((error.status, error.code, str(error)))
            except Exception:
                log.exception("Document processing failed")
                channel.send((500, "processing_failed", "Unexpected extraction failure."))
                return
            finally:
                # Avoid retaining the previous upload while blocked on the next request.
                del job


class Worker:
    def __init__(self, timeout=120.0):
        self.timeout = timeout
        self.lock = Lock()
        self.process = None
        self.channel = None

    def close(self):
        if self.channel is not None:
            self.channel.close()
            self.channel = None
        if self.process is not None:
            self.process.join(timeout=0.5)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(timeout=3)
            self.process.close()
            self.process = None

    def _start(self):
        self.close()
        context = mp.get_context("spawn")
        self.channel, other = context.Pipe()
        self.process = context.Process(target=_serve, args=(other,), daemon=True)
        self.process.start()
        other.close()

    def run(self, data: bytes, filename: str) -> bytes:
        if not self.lock.acquire(blocking=False):
            raise ParseError("busy", "Parser is busy. Retry shortly.", 503)
        try:
            if self.process is None or not self.process.is_alive():
                self._start()
            self.channel.send((data, filename))
            if not self.channel.poll(self.timeout):
                self.close()
                raise ParseError("timeout", "Document exceeded the processing time limit.", 504)
            status, code, payload = self.channel.recv()
            if status != 200:
                if status >= 500:
                    self.close()
                raise ParseError(code, payload, status)
            return payload
        except (EOFError, OSError, BrokenPipeError) as exc:
            self.close()
            raise ParseError("worker_failed", "Parser process stopped unexpectedly.", 503) from exc
        finally:
            self.lock.release()
