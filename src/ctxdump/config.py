from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MAX_LEVEL = 4


def parse_level(value) -> int:
    n = int(value)
    if not 0 <= n <= MAX_LEVEL:
        raise ValueError(f"level must be 0-{MAX_LEVEL}, got {n}")
    return n


def _glob_to_re(pattern: str) -> re.Pattern:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if pattern[i:i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i:i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out))


@dataclass
class Settings:
    level: int = 1
    max_body_lines: int = 5
    skip: bool = False
    explicit: bool = False       # a rule with an explicit level matched this path
    rule_index: int = -1         # index of the matching rule, -1 if none
    content: bool | None = None  # explicit include/exclude of a file's content (UI checkbox)

@dataclass
class Rule:
    pattern: str
    level: int | None = None
    max_body_lines: int | None = None
    skip: bool = False
    _re: re.Pattern = field(init=False, repr=False)
    _has_slash: bool = field(init=False, repr=False)

    def __post_init__(self) -> None:
        p = self.pattern.replace("\\", "/").removeprefix("./")
        if p.endswith("/"):
            p += "**"
        self.pattern = p
        self._re = _glob_to_re(p)
        self._has_slash = "/" in p

    def matches(self, rel: str) -> bool:
        if self._re.fullmatch(rel):
            return True
        if not self._has_slash:  # bare pattern like *.md matches the file name anywhere
            return bool(self._re.fullmatch(rel.rsplit("/", 1)[-1]))
        return False


@dataclass
class Config:
    defaults: Settings = field(default_factory=Settings)
    rules: list[Rule] = field(default_factory=list)
    budget: int | None = None           # used in a later milestone
    max_plain_bytes: int = 40_000       # cap for non-code files shown in full
    include_docs: bool = False          # show docs in full instead of listing them
    include_other: bool = False         # show unsupported file types in full
    max_file_bytes: int = 1_000_000     # larger files are listed without being read
    split: bool = False                 # cut the bundle into parts of `budget` tokens instead of trimming

    def resolve(self, rel: str) -> Settings:
        d = self.defaults
        for i, r in enumerate(self.rules):
            if r.matches(rel):
                return Settings(
                    level=r.level if r.level is not None else d.level,
                    max_body_lines=r.max_body_lines if r.max_body_lines is not None else d.max_body_lines,
                    skip=r.skip,
                    explicit=r.level is not None,
                    rule_index=i,
                )
        return Settings(d.level, d.max_body_lines, False)


def load_config(path: Path) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    cfg = Config()
    d = raw.get("default", {})
    if "level" in d:
        cfg.defaults.level = parse_level(d["level"])
    if "max_body_lines" in d:
        cfg.defaults.max_body_lines = int(d["max_body_lines"])
    cfg.budget = d.get("budget")
    cfg.max_plain_bytes = int(d.get("max_plain_bytes", cfg.max_plain_bytes))
    cfg.include_docs = bool(d.get("include_docs", False))
    cfg.include_other = bool(d.get("include_other", False))
    cfg.max_file_bytes = int(d.get("max_file_bytes", cfg.max_file_bytes))
    cfg.split = bool(d.get("split", False))
    for r in raw.get("rule", []):
        if "path" not in r:
            raise ValueError("every [[rule]] needs a 'path'")
        cfg.rules.append(
            Rule(
                r["path"],
                level=parse_level(r["level"]) if "level" in r else None,
                max_body_lines=int(r["max_body_lines"]) if "max_body_lines" in r else None,
                skip=bool(r.get("skip", False)),
            )
        )
    return cfg


def parse_cli_rule(spec: str) -> Rule:
    pattern, sep, value = spec.rpartition(":")
    if not sep or not pattern:
        raise ValueError(f"bad --rule '{spec}', expected PATTERN:LEVEL or PATTERN:skip")
    if value.lower() == "skip":
        return Rule(pattern, skip=True)
    return Rule(pattern, level=parse_level(value))