from __future__ import annotations

from pathlib import Path

import pytest

from ctxdump.engine import strip_source
from ctxdump.languages import lang_for

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = Path(__file__).parent / "golden"
LEVELS = (1, 2, 3)
CASES = [
    (p.name, level)
    for p in sorted(FIXTURES.iterdir())
    if lang_for(p.name) is not None
    for level in LEVELS
]


@pytest.mark.parametrize("name,level", CASES)
def test_golden(name, level, update_golden):
    data = (FIXTURES / name).read_bytes().replace(b"\r\n", b"\n")
    out = strip_source(data, lang_for(name), level, 5).text
    golden = GOLDEN / f"{name}.L{level}.txt"
    if update_golden:
        GOLDEN.mkdir(exist_ok=True)
        golden.write_text(out, encoding="utf-8", newline="\n")
        return
    assert golden.exists(), f"missing {golden.name}: run `pytest --update-golden` and review it"
    assert out == golden.read_text(encoding="utf-8").replace("\r\n", "\n")