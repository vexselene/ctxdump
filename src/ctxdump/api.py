from __future__ import annotations

import copy
import json
import math
import os
import re
import sys
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import __version__
from .budget import fit_budget
from .config import Config, Settings, load_config, parse_level
from .core import EntryCache, cached_entry, entry_for
from .jobs import Job, Jobs
from .render import render
from .scan import FileInfo, scan
from .selection import Selection
from .split import part_name, split_bundle
from .tokens import estimate_tokens
from . import logs
from .paths import default_state_dir as _default_state_dir

BADGES = {0: "full", 1: "light", 2: "signatures", 3: "api only", 4: "tree only"}
MAX_PREVIEW_CHARS = 200_000
MAX_RECENT = 8
LINE_OVERHEAD = 12   # rough tokens a listed file adds to the tree
FILE_OVERHEAD = 15   # rough tokens a file's wrapper adds


class ApiError(Exception):
    """A problem the caller caused or can fix; the message is safe to show."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code            # a short machine-readable reason, e.g. "exists"


def _level(value) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        return parse_level(value)
    except (TypeError, ValueError):
        raise ApiError("level must be a number from 0 to 4") from None


THEMES = ("system", "light", "dark")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(name: str) -> str:
    """A file name that is safe to create on any system, or an ApiError."""
    n = name.strip() if isinstance(name, str) else ""
    if not n:
        raise ApiError("enter a file name")
    if len(n) > 150:
        raise ApiError("that file name is too long")
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', n):
        raise ApiError('a file name cannot contain < > : " / \\ | ? * or control characters')
    if n in (".", "..") or n.endswith((" ", ".")):
        raise ApiError("a file name cannot end with a space or a dot")
    if n.split(".")[0].upper() in WINDOWS_RESERVED:
        raise ApiError("that name is reserved on Windows; pick another")
    return n

@dataclass
class Project:
    root: Path
    cfg: Config
    infos: list[FileInfo]
    user: Selection = field(default_factory=Selection)   # choices made by the person
    auto: Selection = field(default_factory=Selection)   # choices made by "fit to budget"
    cache: EntryCache = field(default_factory=EntryCache)

    def __post_init__(self) -> None:
        self.by_path = {i.path: i for i in self.infos}
        self.dirs = {""}
        for p in self.by_path:
            parts = p.split("/")
            for i in range(1, len(parts)):
                self.dirs.add("/".join(parts[:i]))

    @property
    def name(self) -> str:
        return self.root.name or "project"

    def fork(self) -> "Project":
        """An independent copy: same folder and scan, its own settings and choices. The cache is shared,
        since its entries are keyed by file signature and settings and so are valid for both."""
        return Project(
            self.root, copy.deepcopy(self.cfg), self.infos,
            user=Selection.from_dict(self.user.to_dict()),
            auto=Selection.from_dict(self.auto.to_dict()),
            cache=self.cache,
        )

    def resolver(self):
        """Config rules, then the automatic fit, then the person's own choices on top."""
        return self.user.resolver(self.cfg, base=self.auto.resolver(self.cfg))


def _included(info: FileInfo, s: Settings, cfg: Config) -> bool:
    """Best guess at whether a file's content is part of the bundle, before it is rendered."""
    if s.level == 4:
        return False
    if s.content is not None:
        return s.content
    if info.kind in ("docs", "other") and (s.explicit or s.level == 0):
        return True
    return info.default_checked(cfg)


def _badge(info: FileInfo, s: Settings, included: bool) -> str:
    if s.skip:
        return "hidden"
    if info.kind == "code":
        return BADGES[s.level] if included else "tree only"
    return "full" if included else "omitted"


class Api:
    """Everything a front end needs, as plain Python calls returning JSON-friendly data.

    Slow operations are jobs: they return a job id to poll with job() and stop with cancel().
    """

    def __init__(self, allow_root: str | Path | None = None, state_dir: str | Path | None = None) -> None:
        self.allow_root = Path(allow_root).resolve() if allow_root else None
        self.state_dir = Path(state_dir) if state_dir else _default_state_dir()
        self.jobs = Jobs()
        self._project: Project | None = None
        self._lock = threading.RLock()

    # --- tabs ----------------------------------------------------------------------------

    def new_tab(self, duplicate: bool = False) -> "Api":
        """A separate workspace for another browser tab. It shares only what lives on disk (preferences,
        recent folders) and the allowed folder; the project, choices and jobs are its own.
        With `duplicate`, it starts from a copy of this one's project."""
        child = Api(allow_root=self.allow_root, state_dir=self.state_dir)
        if duplicate:
            with self._lock:
                pr = self._project
            if pr is not None:
                child._project = pr.fork()
        return child

    def close(self) -> None:
        """Stop whatever this workspace is still doing."""
        self.jobs.cancel_all()

    # --- guards ------------------------------------------------------------------------

    def _check_allowed(self, path: Path) -> None:
        if self.allow_root is not None and not path.resolve().is_relative_to(self.allow_root):
            raise ApiError("that folder is outside the allowed location")

    def _require(self) -> Project:
        with self._lock:
            if self._project is None:
                raise ApiError("no project is open")
            return self._project

    @staticmethod
    def _known(pr: Project, rel: str, want: str = "any") -> str:
        """Normalize a client-supplied relative path and check it belongs to the project."""
        if not isinstance(rel, str):
            raise ApiError("bad path")
        p = rel.replace("\\", "/")
        if p.startswith("/") or (len(p) > 1 and p[1] == ":"):
            raise ApiError("bad path")
        parts = [x for x in p.split("/") if x not in ("", ".")]
        if ".." in parts:
            raise ApiError("bad path")
        out = "/".join(parts)
        is_file, is_dir = out in pr.by_path, out in pr.dirs
        if not (is_file or is_dir) or (want == "file" and not is_file):
            raise ApiError("unknown path")
        return out

    # --- recent folders and folder browsing ---------------------------------------------

    def recent(self) -> list[str]:
        try:
            items = json.loads((self.state_dir / "recent.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [p for p in items if isinstance(p, str) and os.path.isdir(p)][:MAX_RECENT]

    def _remember(self, path: Path) -> None:
        items = [str(path)] + [p for p in self.recent() if p != str(path)]
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            (self.state_dir / "recent.json").write_text(json.dumps(items[:MAX_RECENT]), encoding="utf-8")
        except OSError:
            pass  # remembering is a convenience, never an error

    def roots(self) -> list[dict]:
        """Places to start browsing: the allowed folder, or the home folder and drives."""
        if self.allow_root is not None:
            return [{"name": self.allow_root.name or str(self.allow_root), "path": str(self.allow_root)}]
        out = [{"name": "Home", "path": str(Path.home())}]
        if sys.platform == "win32":
            out += [{"name": f"{c}:", "path": f"{c}:\\"}
                    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]
        else:
            out.append({"name": "/", "path": "/"})
        return out

    def list_dir(self, path: str | None = None) -> dict:
        """Sub-folders of a folder, for the in-page folder browser."""
        p = Path(path).expanduser() if path else (self.allow_root or Path.home())
        try:
            p = p.resolve()
        except OSError as exc:
            raise ApiError(f"cannot open that folder: {exc}") from None
        self._check_allowed(p)
        if not p.is_dir():
            raise ApiError("not a folder")
        try:
            names = sorted(
                (d.name for d in os.scandir(p) if d.is_dir(follow_symlinks=False) and not d.name.startswith(".")),
                key=str.lower,
            )
        except OSError as exc:
            raise ApiError(f"cannot read that folder: {exc.strerror or exc}") from None
        parent = p.parent if p.parent != p else None
        if parent is not None and self.allow_root is not None and not parent.is_relative_to(self.allow_root):
            parent = None
        return {"path": str(p), "parent": str(parent) if parent else None, "dirs": names}

    # --- preferences (shared by every tab, kept between sessions) ------------------------------------

    def _read_prefs(self) -> dict:
        try:
            raw = json.loads((self.state_dir / "prefs.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        return raw if isinstance(raw, dict) else {}

    def prefs(self) -> dict:
        raw = self._read_prefs()
        theme = raw.get("theme") if raw.get("theme") in THEMES else "system"
        save_dir = raw.get("save_dir")
        if not (isinstance(save_dir, str) and os.path.isdir(save_dir)):
            downloads = Path.home() / "Downloads"
            save_dir = str(downloads if downloads.is_dir() else Path.home())
        return {
            "theme": theme, "save_dir": save_dir,
            "log": raw.get("log") is True, "log_path": str(self.state_dir / "ctxdump.log"),
        }

    def set_prefs(self, **changes) -> dict:
        raw = self._read_prefs()
        for key, value in changes.items():
            if key == "theme":
                if value not in THEMES:
                    raise ApiError("theme must be system, light or dark")
                raw["theme"] = value
            elif key == "save_dir":
                if not isinstance(value, str):
                    raise ApiError("bad folder")
                raw["save_dir"] = value
            elif key == "log":
                if not isinstance(value, bool):
                    raise ApiError("log must be true or false")
                raw["log"] = value
            else:
                raise ApiError(f"unknown preference: {key}")
        with self._lock:
            try:
                self.state_dir.mkdir(parents=True, exist_ok=True)
                (self.state_dir / "prefs.json").write_text(json.dumps(raw), encoding="utf-8")
            except OSError:
                pass  # preferences are a convenience, never an error
        if "log" in changes:
            if raw.get("log"):
                logs.enable(self.state_dir / "ctxdump.log")
            else:
                logs.disable()
        return self.prefs()
    
    # --- opening a project ----------------------------------------------------------------

    def open_project(self, path: str) -> str:
        p = Path(path).expanduser()
        try:
            p = p.resolve()
        except OSError as exc:
            raise ApiError(f"cannot open that folder: {exc}") from None
        if not p.is_dir():
            raise ApiError("not a folder")
        self._check_allowed(p)

        def run(job: Job):
            cfg = Config()
            cfg_file = p / ".ctxdump.toml"
            if cfg_file.is_file():
                try:
                    cfg = load_config(cfg_file)
                except (ValueError, OSError) as exc:
                    raise ApiError(f".ctxdump.toml: {exc}") from None
            job.progress(0, 0, "scanning")
            infos = scan(p, cfg)
            job.check()
            pr = Project(p, cfg, infos)
            with self._lock:
                self._project = pr
            self._remember(p)
            return self.state()

        return self.jobs.start("open", run).id

    def state(self) -> dict:
        with self._lock:
            pr = self._project
        out = {"version": __version__, "open": pr is not None, "recent": self.recent()}
        if pr is not None:
            c = pr.cfg
            out.update(
                root=str(pr.root), name=pr.name,
                settings={
                    "default_level": c.defaults.level, "max_body_lines": c.defaults.max_body_lines,
                    "include_docs": c.include_docs, "include_other": c.include_other,
                    "budget": c.budget, "split": c.split,
                },
            )
        return out

    def set_settings(self, **changes) -> dict:
        pr = self._require()
        c = pr.cfg
        for key, value in changes.items():
            if key == "default_level":
                c.defaults.level = _level(value)
            elif key == "max_body_lines":
                if not isinstance(value, int) or value < 0:
                    raise ApiError("max_body_lines must be a non-negative number")
                c.defaults.max_body_lines = value
            elif key in ("include_docs", "include_other"):
                setattr(c, key, bool(value))
            elif key == "budget":
                if value is not None and (not isinstance(value, int) or value <= 0):
                    raise ApiError("budget must be a positive number")
                c.budget = value
            elif key == "split":
                if not isinstance(value, bool):
                    raise ApiError("split must be true or false")
                c.split = value
            else:
                raise ApiError(f"unknown setting: {key}")
        return self.state()["settings"]

    # --- selection ----------------------------------------------------------------------------

    def _files_under(self, pr: Project, rel: str) -> list[str]:
        if rel in pr.by_path:
            return [rel]
        below = rel + "/" if rel else ""
        return [p for p in pr.by_path if p.startswith(below)]

    def set_checked(self, path: str, checked: bool) -> dict:
        pr = self._require()
        rel = self._known(pr, path)
        pr.user.set(rel, checked=bool(checked))
        if checked:
            # A file sitting at "tree only" would stay empty; give it a real level.
            resolve = pr.resolver()
            fallback = pr.cfg.defaults.level if pr.cfg.defaults.level != 4 else 1
            for p in self._files_under(pr, rel):
                if resolve(p).level == 4:
                    pr.user.set(p, level=fallback, cascade=False)
        return {"ok": True}

    def set_level(self, path: str, level: int | None) -> dict:
        pr = self._require()
        rel = self._known(pr, path)
        if level is None:
            pr.user.set(rel, level=None)
        else:
            lv = _level(level)
            if lv == 4:
                pr.user.set(rel, level=4)
            else:
                pr.user.set(rel, level=lv, checked=True)   # picking a level means "include it"
        return {"ok": True}

    def set_hidden(self, path: str, hidden: bool | None) -> dict:
        pr = self._require()
        pr.user.set(self._known(pr, path), hidden=None if hidden is None else bool(hidden))
        return {"ok": True}

    def reset(self) -> dict:
        pr = self._require()
        pr.user.clear()
        pr.auto.clear()
        return {"ok": True}

    def clear_fit(self) -> dict:
        self._require().auto.clear()
        return {"ok": True}

    # --- the tree ----------------------------------------------------------------------------

    def tree(self) -> dict:
        pr = self._require()
        resolve = pr.resolver()
        root = {"type": "dir", "path": "", "name": pr.name, "children": {}}
        render_entries, all_cached = [], True
        listed = hidden_n = 0

        for info in pr.infos:
            s = resolve(info.path)
            hidden = s.skip
            entry, found = None, False
            if not hidden:
                found, entry = cached_entry(pr.root, info.path, s, pr.cfg, pr.cache)
                if not found:
                    all_cached = False
                elif entry is not None:
                    render_entries.append(entry)
            included = (entry.text is not None) if found and entry is not None else _included(info, s, pr.cfg)
            if hidden:
                included, hidden_n = False, hidden_n + 1
            if entry is not None and found:
                tokens, exact = entry.tokens, True
            else:
                tokens, exact = (info.quick_tokens if included else 0), not included
            node = {
                "type": "file", "path": info.path, "name": info.path.rsplit("/", 1)[-1],
                "kind": info.kind, "lang": info.lang, "size": info.size,
                "checked": included, "hidden": hidden,
                "level": s.level if info.kind == "code" else None,
                "pinned": bool(s.explicit), "badge": _badge(info, s, included),
                "tokens": tokens, "exact": exact,
                "lines": entry.lines if entry is not None else 0,
                "note": (entry.note if entry is not None else "") or ("too large" if info.too_large else ""),
            }
            listed += 1
            parts = info.path.split("/")
            cur = root
            for i, part in enumerate(parts[:-1]):
                nxt = cur["children"].get(part)
                if nxt is None:
                    nxt = {"type": "dir", "path": "/".join(parts[:i + 1]), "name": part, "children": {}}
                    cur["children"][part] = nxt
                cur = nxt
            cur["children"][parts[-1]] = node

        def finish(d: dict) -> set:
            kids = sorted(d["children"].values(), key=lambda c: (c["type"] != "dir", c["name"].lower()))
            total = chosen = tokens = 0
            exact, levels = True, set()
            for c in kids:
                if c["type"] == "dir":
                    levels |= finish(c)
                    total += c["n_files"]
                    chosen += c["n_included"]
                    tokens += c["tokens"]
                    exact = exact and c["exact"]
                elif not c["hidden"]:
                    total += 1
                    chosen += 1 if c["checked"] else 0
                    tokens += c["tokens"]
                    exact = exact and c["exact"]
                    if c["lang"]:
                        levels.add(c["level"])
            d["children"] = kids
            d["n_files"], d["n_included"], d["tokens"], d["exact"] = total, chosen, tokens, exact
            d["checked"] = "partial" if 0 < chosen < total else bool(total and chosen == total)
            d["level"] = next(iter(levels)) if len(levels) == 1 else ("mixed" if levels else None)
            return levels

        finish(root)
        parts = None
        if all_cached:
            full = render(pr.name, render_entries, __version__)
            meter, meter_exact = estimate_tokens(full), True
            if pr.cfg.split and pr.cfg.budget:
                parts = len(split_bundle(pr.name, render_entries, __version__, pr.cfg.budget, full=full))
        else:
            meter = root["tokens"] + FILE_OVERHEAD * root["n_included"] + LINE_OVERHEAD * (listed - hidden_n)
            meter_exact = False
            if pr.cfg.split and pr.cfg.budget:
                parts = max(1, math.ceil(meter / pr.cfg.budget))
        return {
            "project": {"name": pr.name, "root": str(pr.root)},
            "root": root,
            "totals": {
                "files": listed, "included": root["n_included"], "hidden": hidden_n,
                "tokens": meter, "exact": meter_exact, "budget": pr.cfg.budget,
                "split": pr.cfg.split, "parts": parts,
            },
        }

    def preview(self, path: str) -> dict:
        """What a file would contribute to the bundle, even if it is currently left out."""
        pr = self._require()
        rel = self._known(pr, path, want="file")
        info = pr.by_path[rel]
        s = pr.resolver()(rel)
        ps = replace(s, skip=False, content=True)
        if ps.level == 4:
            ps = replace(ps, level=pr.cfg.defaults.level if pr.cfg.defaults.level != 4 else 1)
        entry = entry_for(pr.root, rel, ps, pr.cfg, pr.cache)
        included = _included(info, s, pr.cfg) and not s.skip
        out = {
            "path": rel, "kind": info.kind, "included": included,
            "level": ps.level if info.kind == "code" else None,
            "badge": _badge(info, ps, True), "text": None, "tokens": 0,
            "lines": 0, "note": "", "truncated": False,
        }
        if entry is not None:
            text = entry.text
            if text is not None and len(text) > MAX_PREVIEW_CHARS:
                text, out["truncated"] = text[:MAX_PREVIEW_CHARS], True
            out.update(text=text, tokens=entry.tokens, lines=entry.lines, note=entry.note)
        return out

    # --- jobs ---------------------------------------------------------------------------------

    def job(self, job_id: str) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise ApiError("unknown job")
        return job.to_dict()

    def cancel(self, job_id: str) -> dict:
        return {"cancelled": self.jobs.cancel(job_id)}

    def _collect(self, pr: Project, job: Job) -> list:
        resolve = pr.resolver()
        total = len(pr.infos)
        entries = []
        for n, info in enumerate(pr.infos, 1):
            job.check()
            s = resolve(info.path)
            if not s.skip:
                e = entry_for(pr.root, info.path, s, pr.cfg, pr.cache)
                if e is not None:
                    entries.append(e)
            if n % 25 == 0 or n == total:
                job.progress(n, total, "rendering")
        return entries

    def _measure(self, pr: Project):
        return lambda es: estimate_tokens(render(pr.name, es, __version__))

    def analyze(self) -> str:
        """Render every included file (cached), so the tree can show exact token counts."""
        pr = self._require()

        def run(job: Job):
            entries = self._collect(pr, job)
            return {"files": len(entries), "tokens": self._measure(pr)(entries)}

        return self.jobs.start("analyze", run).id

    def fit(self, target: int | None = None) -> str:
        """Lower detail until the bundle fits, and keep the result visible in the tree."""
        pr = self._require()
        goal = target if target is not None else pr.cfg.budget
        if not isinstance(goal, int) or goal <= 0:
            raise ApiError("set a positive budget first")

        def run(job: Job):
            pr.auto.clear()
            entries = self._collect(pr, job)
            info = fit_budget(pr.root, entries, pr.cfg, goal, self._measure(pr),
                              resolver=pr.resolver(), cache=pr.cache)
            lowered = 0
            for e in entries:
                if e.lowered_from:
                    lowered += 1
                    if e.lang is None:
                        pr.auto.set(e.path, checked=False, cascade=False)
                    else:
                        pr.auto.set(e.path, level=e.level, cascade=False)
            return {"target": info.target, "final_tokens": info.final_tokens,
                    "met": info.met, "lowered": lowered}

        return self.jobs.start("fit", run).id

    def bundle(self, budget: int | None = None, split: bool | None = None, view: bool = False) -> str:
        """Build the bundle. A budget lowers detail for this bundle only. With `split` (default: the
        project's setting) the result is cut into parts of `cfg.budget` tokens instead. With `view`, the
        job has its own kind, so showing the output never cancels a copy or save in progress."""
        pr = self._require()
        if budget is not None and (not isinstance(budget, int) or budget <= 0):
            raise ApiError("budget must be a positive number")
        if split is not None and not isinstance(split, bool):
            raise ApiError("split must be true or false")
        use_split = pr.cfg.split if split is None else split
        limit = pr.cfg.budget if use_split else 0
        if use_split and not limit:
            raise ApiError("choose a budget first; it becomes the size of each part")

        def run(job: Job):
            return self._bundle_result(pr, job, budget, limit)

        return self.jobs.start("output" if view else "bundle", run).id

    def _build_parts(self, pr: Project, job: Job, budget: int | None, limit: int):
        entries = self._collect(pr, job)
        info = None
        if budget:
            info = fit_budget(pr.root, entries, pr.cfg, budget, self._measure(pr),
                              resolver=pr.resolver(), cache=pr.cache)
        return entries, info, split_bundle(pr.name, entries, __version__, limit, info)

    def _bundle_result(self, pr: Project, job: Job, budget: int | None, limit: int) -> dict:
        entries, info, parts = self._build_parts(pr, job, budget, limit)
        return {
            "parts": [{"index": p.index, "count": p.count, "tokens": p.tokens, "files": p.files, "text": p.text}
                      for p in parts],
            "tokens": sum(p.tokens for p in parts), "files": len(entries), "split": len(parts) > 1,
            "budget": None if info is None else
            {"target": info.target, "final_tokens": info.final_tokens, "met": info.met},
        }

    # --- saving to disk ---------------------------------------------------------------------------

    def _writable_dir(self, directory: str) -> Path:
        if not isinstance(directory, str) or not directory.strip():
            raise ApiError("choose a folder to save into")
        try:
            p = Path(directory).expanduser().resolve()
        except OSError as exc:
            raise ApiError(f"cannot use that folder: {exc}") from None
        if not p.is_dir():
            raise ApiError("that folder does not exist")
        self._check_allowed(p)
        if not os.access(p, os.W_OK):
            raise ApiError("ctxdump cannot write to that folder")
        return p

    def save(self, directory: str, name: str, overwrite: bool = False) -> str:
        """Write the bundle to a folder on this computer. Several parts become several files.
        Existing files are only replaced when `overwrite` is true."""
        pr = self._require()
        folder = self._writable_dir(directory)
        fname = safe_filename(name)
        limit = pr.cfg.budget if pr.cfg.split else 0
        if pr.cfg.split and not limit:
            raise ApiError("choose a budget first; it becomes the size of each part")

        def run(job: Job):
            _, _, parts = self._build_parts(pr, job, None, limit)
            targets = [folder / part_name(fname, p.index, p.count) for p in parts]
            clash = [t.name for t in targets if t.exists()]
            if clash and not overwrite:
                raise ApiError("already exists: " + ", ".join(clash), code="exists")
            written = []
            for part, target in zip(parts, targets):
                data = part.text.encode("utf-8")
                if overwrite:
                    tmp = target.with_name(target.name + ".tmp")
                    tmp.write_bytes(data)
                    os.replace(tmp, target)
                else:
                    with open(target, "xb") as f:      # refuses to clobber anything that appeared meanwhile
                        f.write(data)
                written.append({"path": str(target), "bytes": len(data), "tokens": part.tokens})
            self.set_prefs(save_dir=str(folder))
            return {"dir": str(folder), "files": written}

        return self.jobs.start("save", run).id