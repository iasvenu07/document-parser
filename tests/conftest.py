from pathlib import Path

import pytest

from docparse.pipeline import Parser

SAMPLES = Path(__file__).parent / "samples"


@pytest.fixture(scope="session")
def samples():
    return SAMPLES


@pytest.fixture(scope="session")
def parse_sample():
    parser = Parser()
    cache = {}

    def parse(name):
        if name not in cache:
            cache[name] = parser.parse((SAMPLES / name).read_bytes(), name)
        return cache[name]

    return parse
