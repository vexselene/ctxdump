from __future__ import annotations

import collections
import io
import json
import os
import sys
import threading
import time
from pathlib import Path

from .paths import default_state_dir

MAX_BYTES = 1_000_000

_lock = threading.RLock()
_file = None
_path: Path | None = None
_recent: collections.deque = collections.deque(maxlen=40)
_originals: tuple | None = None
_had_terminal = False
_at_line_start = True


def _is_tty(stream) -> bool:
    try:
        return bool(stream and stream.isatty())
    except Exception:  # noqa: BLE001
        return False


class _Tee(io.TextIOBase):
    """Stands in for stdout and stderr. A windowed app has none (they are None), so printing would
    crash; this always accepts text, passes it to the real stream when there is one, and records it."""

    def __init__(self, real) -> None:
        self._real = real

    @property
    def encoding(self) -> str:
        return "utf-8"

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return _is_tty(self._real)

    def write(self, text) -> int:
        text = text if isinstance(text, str) else str(text)
        _record(text)
        if self._real is not None:
            try:
                self._real.write(text)
            except UnicodeEncodeError:
                # A console that cannot show some character: substitute it rather than lose the write.
                encoding = getattr(self._real, "encoding", None) or "ascii"
                try:
                    self._real.write(text.encode(encoding, "replace").decode(encoding))
                except Exception:  # noqa: BLE001
                    pass
            except Exception:  # noqa: BLE001
                pass
        return len(text)

    def reconfigure(self, **kwargs) -> None:
        """Real console streams can switch encoding (`-o -` asks for UTF-8); pass the request on when possible."""
        change = getattr(self._real, "reconfigure", None)
        if change is not None:
            try:
                change(**kwargs)
            except Exception:  # noqa: BLE001
                pass

    def flush(self) -> None:
        if self._real is not None:
            try:
                self._real.flush()
            except Exception:  # noqa: BLE001
                pass


def _record(text: str) -> None:
    global _at_line_start
    with _lock:
        for line in text.splitlines():
            if line.strip():
                _recent.append(line.rstrip())
        if _file is None:
            return
        try:
            out = []
            for chunk in text.splitlines(keepends=True):
                if _at_line_start:
                    out.append(time.strftime("%Y-%m-%d %H:%M:%S "))
                out.append(chunk)
                _at_line_start = chunk.endswith("\n")
            _file.write("".join(out))
            _file.flush()
        except OSError:
            pass


def install() -> None:
    """Make printing to stdout and stderr always safe, and remember whether there was a terminal."""
    global _originals, _had_terminal
    with _lock:
        if _originals is not None:
            return
        _had_terminal = _is_tty(sys.stderr)
        _originals = (sys.stdout, sys.stderr)
        sys.stdout = _Tee(sys.stdout)
        sys.stderr = _Tee(sys.stderr)


def uninstall() -> None:
    global _originals
    with _lock:
        disable()
        if _originals is None:
            return
        if isinstance(sys.stdout, _Tee):
            sys.stdout = _originals[0]
        if isinstance(sys.stderr, _Tee):
            sys.stderr = _originals[1]
        _originals = None


def enable(path: str | Path) -> bool:
    """Start writing everything printed to a log file. Returns False if the file cannot be opened."""
    global _file, _path, _at_line_start
    with _lock:
        install()
        disable()
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.stat().st_size > MAX_BYTES:
                os.replace(target, target.with_name(target.name + ".1"))
            _file = open(target, "a", encoding="utf-8", errors="replace")
        except OSError:
            _file = None
            return False
        _path = target
        _at_line_start = True
        from . import __version__

        _record(f"--- ctxdump {__version__} started ({sys.platform}, frozen={getattr(sys, 'frozen', False)}) ---\n")
        return True


def disable() -> None:
    global _file
    with _lock:
        if _file is not None:
            try:
                _file.close()
            except OSError:
                pass
        _file = None


def is_enabled() -> bool:
    return _file is not None


def log_path() -> Path | None:
    return _path if _file is not None else None


def recent(n: int = 8) -> list[str]:
    """The last lines that were printed, for showing why startup failed."""
    return list(_recent)[-n:]


def had_terminal() -> bool:
    return _had_terminal


def init(state_dir: str | Path | None = None) -> bool:
    """Turn logging on at start-up if the saved preference says so."""
    folder = Path(state_dir) if state_dir else default_state_dir()
    try:
        prefs = json.loads((folder / "prefs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if isinstance(prefs, dict) and prefs.get("log") is True:
        return enable(folder / "ctxdump.log")
    return False