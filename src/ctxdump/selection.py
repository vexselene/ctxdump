from __future__ import annotations

from dataclasses import dataclass, replace

from .config import Config
from .core import Resolver

UNSET = object()


@dataclass
class Override:
    checked: bool | None = None   # include the file's content? (None = default for its kind)
    level: int | None = None      # detail level 0-4 (None = default)
    hidden: bool | None = None    # leave the file out of the bundle entirely

    def empty(self) -> bool:
        return self.checked is None and self.level is None and self.hidden is None


def _norm(path: str) -> str:
    p = path.replace("\\", "/").strip("/")
    return "" if p == "." else p


class Selection:
    """Per-path choices made in a UI.

    A choice on a folder applies to everything beneath it unless a closer path says
    otherwise. The empty path "" means the whole project.
    """

    def __init__(self) -> None:
        self._o: dict[str, Override] = {}

    def set(self, path: str, *, checked=UNSET, level=UNSET, hidden=UNSET, cascade: bool = True) -> None:
        """Change choices for a path. Pass None to clear one. With cascade, the same
        choices are cleared on everything beneath the path, so a folder's new state
        really applies to all its children."""
        key = _norm(path)
        changes = {
            name: value
            for name, value in (("checked", checked), ("level", level), ("hidden", hidden))
            if value is not UNSET
        }
        if cascade and changes:
            below = key + "/" if key else ""
            for k in list(self._o):
                if k != key and k.startswith(below):
                    for name in changes:
                        setattr(self._o[k], name, None)
                    if self._o[k].empty():
                        del self._o[k]
        o = self._o.setdefault(key, Override())
        for name, value in changes.items():
            setattr(o, name, value)
        if o.empty():
            del self._o[key]

    def clear(self) -> None:
        self._o.clear()

    def resolve_path(self, rel: str) -> Override:
        """The effective choices for a file: the closest ancestor (or itself) wins."""
        key = _norm(rel)
        parts = key.split("/") if key else []
        out = Override()
        for k in [""] + ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]:
            o = self._o.get(k)
            if o is None:
                continue
            if o.checked is not None:
                out.checked = o.checked
            if o.level is not None:
                out.level = o.level
            if o.hidden is not None:
                out.hidden = o.hidden
        return out

    def resolver(self, cfg: Config, base: Resolver | None = None) -> Resolver:
        """Settings for a path: the config's rules (or `base`), overlaid with these choices."""

        def resolve(rel: str):
            s = base(rel) if base is not None else cfg.resolve(rel)
            o = self.resolve_path(rel)
            if o.hidden is not None:
                s = replace(s, skip=o.hidden)
            if o.level is not None:
                s = replace(s, level=o.level, explicit=True)
            if o.checked is not None:
                s = replace(s, content=o.checked)
            return s

        return resolve

    def to_dict(self) -> dict[str, dict]:
        return {
            k: {n: v for n, v in vars(o).items() if v is not None}
            for k, o in sorted(self._o.items())
        }

    @classmethod
    def from_dict(cls, data: dict[str, dict]) -> "Selection":
        sel = cls()
        for path, values in data.items():
            sel.set(path, cascade=False, **values)
        return sel