"""Parse a directory tree into one JSON file per supported input."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from .core import MAX_BYTES, ParseError
from .pipeline import EXTENSIONS
from .worker import Worker


def write_result(path: Path, content: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args(argv)
    if not args.folder.is_dir():
        cli.error("Input must be an existing directory")
    failed = False
    worker = Worker()
    try:
        for path in sorted(args.folder.rglob("*")):
            if path.is_symlink() or not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                continue
            rel = path.relative_to(args.folder)
            try:
                with path.open("rb") as f:
                    data = f.read(MAX_BYTES + 1)
                content = worker.run(data, path.name)
                write_result(args.output / rel.parent / (path.name + ".json"), content)
            except (ParseError, OSError) as exc:
                print(f"{rel} [{getattr(exc, 'code', 'io_error')}] {exc}", file=sys.stderr)
                failed = True
    finally:
        worker.close()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
