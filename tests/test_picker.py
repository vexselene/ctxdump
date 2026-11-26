from __future__ import annotations

import sys
import time

import pytest

from ctxdump import picker
from ctxdump.cli import main


def fake_command(code: str):
    return lambda initial: [sys.executable, "-c", code]


def test_available_needs_a_display_on_linux(monkeypatch):
    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert picker.available() is False
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(picker.shutil, "which", lambda n: "/usr/bin/zenity" if n == "zenity" else None)
    assert picker.available() is True


def test_command_prefers_native_dialogs_and_falls_back_to_tk(monkeypatch):
    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.setattr(picker.shutil, "which", lambda n: f"/usr/bin/{n}" if n == "zenity" else None)
    cmd = picker._command("/home/me/code")
    assert cmd[0] == "zenity" and "--directory" in cmd and "--filename=/home/me/code/" in cmd

    monkeypatch.setattr(picker.shutil, "which", lambda n: f"/usr/bin/{n}" if n == "kdialog" else None)
    assert picker._command(None)[0] == "kdialog"

    monkeypatch.setattr(picker.shutil, "which", lambda n: None)
    monkeypatch.setattr(picker, "_tk_available", lambda: True)
    monkeypatch.delattr(picker.sys, "frozen", raising=False)
    assert picker._command("C:/x") == [sys.executable, "-m", "ctxdump", "--pick-folder=C:/x"]
    monkeypatch.setattr(picker.sys, "frozen", True, raising=False)
    assert picker._command("C:/x") == [sys.executable, "--pick-folder=C:/x"]

    monkeypatch.setattr(picker, "_tk_available", lambda: False)
    assert picker._command(None) is None


def test_the_macos_script_contains_no_user_input(monkeypatch):
    monkeypatch.setattr(picker.sys, "platform", "darwin")
    monkeypatch.setattr(picker.shutil, "which", lambda n: "/usr/bin/osascript")
    cmd = picker._command('"; do shell script "rm -rf ~" --"')
    assert "rm -rf" not in " ".join(cmd)


def test_pick_folder_returns_the_chosen_path(monkeypatch):
    monkeypatch.setattr(picker, "_command", fake_command("import sys; sys.stdout.buffer.write('/tmp/projé\\n'.encode())"))
    assert picker.pick_folder() == "/tmp/projé"


def test_cancelling_the_dialog_returns_none(monkeypatch):
    monkeypatch.setattr(picker, "_command", fake_command("pass"))                 # exit 0, nothing chosen
    assert picker.pick_folder() is None
    monkeypatch.setattr(picker, "_command", fake_command("import sys; sys.exit(1)"))   # zenity/osascript style
    assert picker.pick_folder() is None


def test_a_failing_dialog_raises_with_its_message(monkeypatch):
    monkeypatch.setattr(picker, "_command", fake_command("import sys; print('no display', file=sys.stderr); sys.exit(3)"))
    with pytest.raises(picker.PickerError, match="no display"):
        picker.pick_folder()


def test_a_missing_dialog_raises(monkeypatch):
    monkeypatch.setattr(picker, "_command", lambda initial: None)
    with pytest.raises(picker.PickerError):
        picker.pick_folder()
    monkeypatch.setattr(picker, "_command", lambda initial: ["/no/such/program"])
    with pytest.raises(picker.PickerError, match="could not start"):
        picker.pick_folder()


def test_the_dialog_process_is_killed_on_cancel_and_timeout(monkeypatch):
    monkeypatch.setattr(picker, "_command", fake_command("import time; time.sleep(60)"))
    start = time.monotonic()
    assert picker.pick_folder(should_stop=lambda: True) is None
    assert time.monotonic() - start < 5
    start = time.monotonic()
    assert picker.pick_folder(timeout=0.3) is None
    assert time.monotonic() - start < 5


# --- the command line ------------------------------------------------------------------------------------------

def test_gui_flag_hands_everything_to_the_server(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr("ctxdump.server.run_gui", lambda path, **kw: seen.update(path=path, **kw) or 0)
    assert main(["--gui", str(tmp_path), "--no-browser", "--port", "8123", "--idle-timeout", "5"]) == 0
    assert seen == {"path": str(tmp_path), "host": "127.0.0.1", "port": 8123, "allow_root": None,
                    "open_browser": False, "idle_timeout_min": 5.0}
    assert main(["--gui"]) == 0 and seen["path"] is None                 # no project until one is picked


def test_lan_without_an_allowed_folder_is_an_error(capsys):
    assert main(["--gui", "--host", "0.0.0.0", "--no-browser"]) == 2
    assert "--allow-root" in capsys.readouterr().err


def test_hidden_pick_folder_flag_runs_the_dialog(monkeypatch):
    seen = []
    monkeypatch.setattr("ctxdump.picker.run_dialog", lambda initial: seen.append(initial) or 0)
    assert main(["--pick-folder=/some/where"]) == 0 and seen == ["/some/where"]


def test_the_normal_command_line_still_defaults_to_the_current_folder(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "o.md"
    assert main(["-o", str(out)]) == 0 and "a.py" in out.read_text(encoding="utf-8")