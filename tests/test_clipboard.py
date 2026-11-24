from __future__ import annotations

import subprocess

from ctxdump import clipboard
from ctxdump.cli import main


def test_uses_first_available_tool_on_linux(monkeypatch):
    calls = []
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "xclip" else None)

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["input"]))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(clipboard.subprocess, "run", fake_run)
    assert clipboard.copy_text("héllo · world") == "xclip"
    assert calls == [(["xclip", "-selection", "clipboard"], "héllo · world".encode("utf-8"))]


def test_falls_through_a_failing_tool(monkeypatch):
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("wl-copy", "xsel") else None)

    def fake_run(cmd, **kwargs):
        if cmd[0] == "wl-copy":
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(clipboard.subprocess, "run", fake_run)
    assert clipboard.copy_text("x") == "xsel"


def test_returns_none_without_any_tool(monkeypatch):
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: None)
    assert clipboard.copy_text("x") is None


def test_cli_clipboard_skips_the_default_file(tmp_path, monkeypatch, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    seen = []
    monkeypatch.setattr("ctxdump.cli.copy_text", lambda text: seen.append(text) or "fake")
    monkeypatch.chdir(tmp_path)
    assert main([str(tmp_path), "--clipboard"]) == 0
    assert "## Directory tree" in seen[0]
    assert not list(tmp_path.glob("*.ctxdump.md"))
    assert "copied to the clipboard" in capsys.readouterr().err


def test_cli_clipboard_failure_is_reported(tmp_path, monkeypatch, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    monkeypatch.setattr("ctxdump.cli.copy_text", lambda text: None)
    assert main([str(tmp_path), "--clipboard"]) == 1
    assert "no clipboard tool" in capsys.readouterr().err


def test_cli_clipboard_with_output_does_both(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    out = tmp_path / "out.md"
    monkeypatch.setattr("ctxdump.cli.copy_text", lambda text: "fake")
    assert main([str(tmp_path), "--clipboard", "-o", str(out)]) == 0
    assert out.exists()