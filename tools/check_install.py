import socket
import time
from pathlib import Path
from threading import Thread

import httpx
import uvicorn

import docparse


def main():
    print(docparse.__file__)
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        port = endpoint.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config("docparse.api:app", host="127.0.0.1", port=port, log_level="warning")
        )
        t = Thread(target=server.run, kwargs={"sockets": [endpoint]}, daemon=True)
        t.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                if not t.is_alive():
                    raise RuntimeError("Server stopped at startup")
                time.sleep(0.1)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=130, trust_env=False
            ) as c:
                spec = c.get("/openapi.json").json()
                print("API schema", spec["paths"]["/parse"]["post"]["responses"].keys())
                for name in ["native.pdf", "scanned.pdf", "report.docx"]:
                    file = Path("tests/samples") / name
                    r = c.post("/parse", files={"file": (name, file.read_bytes())})
                    r.raise_for_status()
                    d = r.json()
                    print(name, r.status_code, len(d["elements"]), d["elements"][0]["content"])
        finally:
            server.should_exit = True
            t.join(timeout=8)


if __name__ == "__main__":
    main()
