from __future__ import annotations

import os
import sys
from pathlib import Path


def default_state_dir() -> Path:
    """Where ctxdump keeps its preferences and log: per user, per operating system."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "ctxdump"