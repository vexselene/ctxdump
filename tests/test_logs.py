from __future__ import annotations

import io
import re
import sys

import pytest

from ctxdump import logs
from ctxdump.api import Api, ApiError


@pytest.fixture(autouse=True)
def clean_up():
    yield
    logs.uninstall()


def test_a_missing_console_no_longer_breaks_printing(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    logs.install()
    print("hello")                                  # would raise on a bare None
    print("oops", file=sys.stderr)
    assert logs.recent(2) == ["hello", "oops"]


def test_output_still_reaches_the_real_stream(monkeypatch):
    real = io.StringIO()
    monkeypatch.setattr(sys, "stderr", real)
    logs.install()
    print("visible", file=sys.stderr)
    assert "visible" in real.getvalue()
    assert logs.had_terminal() is False


def test_the_log_file_gets_timestamped_lines_only_while_enabled(tmp_path):
    path = tmp_path / "x.log"
    assert logs.enable(path) and logs.is_enabled() and logs.log_path() == path
    print("first line", file=sys.stderr)
    logs.disable()
    print("second line", file=sys.stderr)
    text = path.read_text(encoding="utf-8")
    assert "first line" in text and "second line" not in text
    assert re.search(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d first line$", text, re.M)
    assert "ctxdump" in text.splitlines()[0]            # the start banner


def test_a_big_log_is_rotated(tmp_path):
    path = tmp_path / "x.log"
    path.write_text("x" * (logs.MAX_BYTES + 10))
    assert logs.enable(path)
    logs.disable()
    assert (tmp_path / "x.log.1").exists() and path.stat().st_size < 1000


def test_an_unwritable_log_path_is_not_an_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert logs.enable(blocker / "sub" / "x.log") is False
    assert not logs.is_enabled()


def test_startup_follows_the_saved_preference(tmp_path):
    (tmp_path / "prefs.json").write_text('{"log": true}')
    assert logs.init(tmp_path) and logs.is_enabled()
    logs.disable()
    (tmp_path / "prefs.json").write_text('{"log": false}')
    assert logs.init(tmp_path) is False
    assert logs.init(tmp_path / "missing") is False


def test_the_setting_is_saved_and_applied(tmp_path):
    api = Api(state_dir=tmp_path / "state")
    assert api.prefs()["log"] is False
    assert api.set_prefs(log=True)["log"] is True
    assert logs.is_enabled() and logs.log_path() == tmp_path / "state" / "ctxdump.log"
    assert api.prefs()["log_path"].endswith("ctxdump.log")
    assert api.set_prefs(log=False)["log"] is False and not logs.is_enabled()
    with pytest.raises(ApiError):
        api.set_prefs(log="yes")