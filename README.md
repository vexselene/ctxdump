# ctxdump

Turn a software project into text that fits an LLM's context window, **keeping the shape of the code and dropping the weight**.

Most tools that pack a repo for an LLM either dump every file or silently cut things off once a limit is hit. ctxdump keeps what an LLM needs to understand a project (imports, types, signatures, doc comments) and strips function bodies, with you in control of how much to strip, per folder or per file. Whatever it leaves out, it says so.

```
src/engine.py   level 0 (full)        ->  the whole file
src/api.py      level 2 (signatures)  ->  def get(self, key: str) -> str:
                                              ...  # 12 lines
tests/          level 4 (tree only)   ->  listed, no content
```

- **Ten languages**: Python, Go, Java, Rust, JavaScript, TypeScript, TSX, Kotlin, C and C++.
- **Five detail levels**, from the full file down to just its name in the tree.
- **A token budget**: trim detail until the bundle fits, or split it into several files instead.
- **A browser interface** with a file tree, tick boxes, live token counts, a preview and copy/save buttons, and a **command line** for scripts. Both produce the same output.
- **Runs on your computer only.** No account, no upload, no telemetry.

## Contents

- [Quick start](#quick-start)
- [Install](#install)
- [Detail levels](#detail-levels)
- [The browser interface](#the-browser-interface)
- [The command line](#the-command-line)
- [Configuration: `.ctxdump.toml`](#configuration-ctxdumptoml)
- [Token budgets and splitting](#token-budgets-and-splitting)
- [What the output looks like](#what-the-output-looks-like)
- [Which files are included](#which-files-are-included)
- [Privacy and security](#privacy-and-security)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## Quick start

**Windows, no Python needed:** download the zip or installer from the project's Releases page, unzip (or install), and double-click **ctxdump**. A small window appears and your browser opens. Pick a folder, tick what you want, press **Copy to clipboard**, and paste into your chat. Closing the small window stops ctxdump.

**With Python 3.11 or newer:**

```bash
pip install .            # from a clone of this repository
ctxdump --gui .          # opens the browser interface on this folder
ctxdump . --level 2 -o bundle.md      # or write a bundle straight from the terminal
```

## Install

### Desktop app (recommended for most people)

Downloads are published with each release. The app has no window of its own: starting it opens ctxdump in your browser and it runs quietly in the background. Stop it with **Settings → Quit** in the page. It also stops by itself 15 minutes after the last tab is closed.

**Windows**
- `ctxdump-<version>-windows.zip`: unzip anywhere and run `ctxdump.exe`.
- `ctxdump-setup-<version>.exe`: a normal installer. It installs for your user (no administrator prompt), adds a Start Menu entry, and can add **Open with ctxdump** to the right-click menu of every folder.
- The app is not code-signed, so Windows SmartScreen may say "Windows protected your PC" the first time. Choose **More info**, then **Run anyway**. You can also drag a folder onto `ctxdump.exe` to open it directly.
- Started from a terminal, it prints normally and works as the command-line tool, though the prompt may come back before it has finished. For scripts, use the Python install.

**macOS**
- `ctxdump-<version>-macos-arm64.dmg` for Apple Silicon, or `-x86_64.dmg` for Intel Macs. Open it and drag ctxdump to Applications.
- The app is not signed or notarized by Apple, so macOS refuses it at first. Right-click it and choose **Open**, then **Open** again. On macOS 15 and later, try to open it, then go to **System Settings → Privacy & Security** and choose **Open Anyway**. Or run `xattr -dr com.apple.quarantine /Applications/ctxdump.app` once.

**Linux**
- `ctxdump-<version>-linux-x86_64.AppImage`: make it executable (`chmod +x`) and run it. Some distributions need `libfuse2` for AppImages; if yours does not have it, run it with `--appimage-extract-and-run`, or use the `.tar.gz` and start `ctxdump/ctxdump`.
- The native folder dialog uses `zenity` or `kdialog` when present, or Tk. Without one, the in-page folder browser is used.

### From source (Windows, macOS, Linux)

Requires **Python 3.11 or newer**.

```bash
git clone <this repository>
cd ctxdump
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install .
ctxdump --version
```

The dependencies are `tree-sitter`, one grammar package per language, and `pathspec`. All of them ship prebuilt wheels for Windows, macOS and Linux, so nothing needs compiling.

## Detail levels

Every file gets one of five levels. Files in languages ctxdump does not parse are handled separately (see [Which files are included](#which-files-are-included)).

| Level | Name | What you get |
|---|---|---|
| 0 | Full | The whole file, unchanged |
| 1 | Light | Function bodies of up to *N* lines are kept (default 5); longer ones are replaced by a marker |
| 2 | Signatures | Every body replaced by a marker. Imports, types, constants, class fields and doc comments stay |
| 3 | API only | Signatures of public items only; private functions, methods and classes are dropped |
| 4 | Tree only | The file appears in the directory tree and nothing else |

A stripped body leaves a marker that says how much was left out:

```python
def process(self, root: Path, budget: Optional[int] = None) -> dict:
    ...  # 24 lines
```

```go
func (s *Store) Get(key string) (string, error) { /* ... 5 lines */ }
```

What counts as "public" at level 3 depends on the language: no leading underscore in Python, a capital letter in Go, no `private` in Java and Kotlin, `pub` in Rust, `export` in JavaScript and TypeScript, not `static` or `private:` in C and C++.

**Supported files:** Python (`.py`, `.pyi`), Go, Java, Rust, JavaScript (`.js`, `.jsx`, `.mjs`, `.cjs`), TypeScript (`.ts`, `.mts`, `.cts`), TSX, Kotlin (`.kt`, `.kts`), C (`.c`), and C++ (`.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx`, `.ipp`, `.inl`, and `.h`).

If a file has a syntax error, ctxdump never emits a broken skeleton: it shows the file unchanged (or lists it only, if it is large) and says why in the report. C and C++ are the exception, because macros often cause local parse errors: there, every function whose signature parsed cleanly is still stripped.

## The browser interface

```bash
ctxdump --gui                 # start with no project; pick one in the page
ctxdump --gui path/to/project # start on a project
```

ctxdump starts a small server on your own computer and opens your default browser. On Windows, double-clicking the app does the same.

**The file tree (left)**
- Tick boxes include or exclude a file's content. Ticking a folder ticks everything inside, and you can untick individual files. A half-ticked folder is shown as partial.
- Each row has a detail badge (`light`, `signatures`, …). Click it to set a level for that file or folder, or to hide it from the bundle entirely. A folder's choice applies to everything inside unless a file overrides it.
- Unticked code files stay in the directory tree without content. Docs and other non-code files start unticked; ticking one includes its full text.
- Token counts appear next to each row. They start as quick estimates (`~`) and become exact once ctxdump has measured everything.
- Keyboard: arrow keys move, Space ticks, Left/Right collapse and expand, Enter opens.

**The preview (right)**
- **File** shows what the selected file contributes, even if it is currently unticked.
- **Output** shows the final bundle exactly as Copy and Save will produce it, including the tree and the report. If the bundle is split, a dropdown selects the part.

**The bottom bar**
- A **budget meter** with presets (8k, 32k, 128k, 200k) and a custom box (`40k`, `1.5m`, `32000`).
- **fit to budget** lowers detail, biggest files first, until the bundle fits; **clear fit** undoes it. Anything you set by hand is lowered last.
- **split into parts** cuts the bundle into several files of up to the budget size instead of trimming it (see below).
- **Copy to clipboard** copies the bundle. If it is split, a dialog lets you copy part by part.
- **Save as file** opens a card where you choose the folder and the file name. It never overwrites without asking.

**Other things**
- **Theme**: the **☾ Dark** button switches between light and dark and is remembered. Settings has a checkbox to follow your system setting instead.
- **Settings**: default level, how many lines *Light* keeps, whether to include docs and other file types.
- **Quitting**: Settings → **Quit ▾** closes this tab, the other tabs, or all of them (which stops ctxdump). Closing the last tab stops ctxdump too.
- **Tabs are independent.** Settings has **Duplicate tab** (a copy of this project that you can change separately) and **New blank tab**. Each tab has its own project, choices and budget.
- On a narrow screen (a phone, or a small window) the page shows one pane at a time with Files and Preview tabs.
- **Log file**: Settings → **Write a log file** is off by default. When on, errors and messages go to `ctxdump.log` in ctxdump's preferences folder (see Privacy), with timestamps, and the file is rotated at 1 MB. Useful when the app runs without a window and something misbehaves.

### Using it from another device

By default the page can only be reached from the computer running ctxdump. To open it from a phone or another computer on your network:

```bash
ctxdump --gui --host 0.0.0.0 --allow-root /path/to/your/projects
```

`--allow-root` is required with a non-local `--host`; ctxdump will only read and save inside that folder. This mode uses plain HTTP, so use it on a network you trust (or through an SSH tunnel). Saving to disk and the native folder dialog only work on the computer running ctxdump; other devices get browser downloads.

## The command line

```text
ctxdump [PATH] [options]
```

`PATH` defaults to the current folder. By default the bundle is written to `<folder name>.ctxdump.md` in the current directory.

| Option | What it does |
|---|---|
| `--level N` | Default detail level, 0 to 4 (default 1) |
| `--max-body-lines N` | At level 1, keep bodies up to this many lines (default 5) |
| `--rule PATTERN:LEVEL` | Per-path override, e.g. `"tests/**:4"` or `"vendor/**:skip"`. Repeatable |
| `--with-docs`, `--with-other` | Include docs / unsupported file types in full |
| `--budget TOKENS` | Lower detail until the bundle fits |
| `--split TOKENS` | Write several files of at most this size instead |
| `--stats` | Print the token cost per directory at each level, then exit |
| `--stats-depth N` | Directory depth for `--stats` (default 2) |
| `-o FILE` | Output file; `-o -` writes to the terminal |
| `--clipboard` | Copy the bundle to the clipboard instead of writing a file |
| `--config FILE`, `--no-config` | Use a specific config file, or ignore `.ctxdump.toml` |
| `--gui` | Open the browser interface (see above), with `--host`, `--port`, `--allow-root`, `--no-browser`, `--idle-timeout MIN` |

Examples:

```bash
ctxdump . --level 2                          # signatures of everything
ctxdump . --level 1 --rule "tests/**:4" --rule "vendor/**:skip"
ctxdump . --stats                            # where do the tokens go?
ctxdump . --budget 32000 -o bundle.md        # trim to fit a 32k window
ctxdump . --split 32000 -o bundle.md         # bundle.part-1-of-3.md, ...
ctxdump . --level 2 --clipboard              # straight to the clipboard
```

In PowerShell, quote patterns that contain `*`, as shown above. Rules given on the command line take priority over rules in `.ctxdump.toml`; `--level` only changes the default.

## Configuration: `.ctxdump.toml`

Put a `.ctxdump.toml` in a project's root and both the command line and the browser interface will use it.

```toml
[default]
level = 1               # default detail level, 0-4
max_body_lines = 5      # level 1 keeps bodies up to this many lines
budget = 60000          # tokens; used by the browser meter and as the split size
include_docs = false    # show README, *.md and docs/ in full
include_other = false   # show unsupported file types in full
split = false           # with a budget: split into parts instead of trimming
max_plain_bytes = 40000 # non-code files larger than this are listed only
max_file_bytes = 1000000 # files larger than this are never read

[[rule]]
path = "src/core/**"
level = 0               # keep the core in full

[[rule]]
path = "tests/**"
level = 4               # list tests, no content

[[rule]]
path = "vendor/**"
skip = true             # leave out entirely
```

Rules are checked from top to bottom and the **first match wins**. Patterns use forward slashes (also on Windows) and the wildcards `*` (within one folder), `**` (across folders) and `?`. A pattern without a slash, like `*.md`, matches a file name anywhere. A rule with an explicit level also pulls in non-code files it matches.

## Token budgets and splitting

All token counts are **estimates** (about one token per four characters), not the exact count of any particular model. Leave some headroom.

**Trimming (`--budget`, or "fit to budget")** lowers detail one level at a time across the whole project, so no file is stripped to nothing while another stays untouched: first every file goes to signatures, then to API-only, and only then to tree-only. Within a step the biggest files go first. Files you pinned with a rule or a click are lowered last. Every change is listed in the report at the end of the bundle. If the budget can't be met, you still get the smallest possible bundle, with a warning.

**Splitting (`--split`, or "split into parts")** keeps all your detail and cuts the bundle into pieces instead. Parts break between files; a file larger than a whole part is cut at line boundaries into labelled pieces. The directory tree comes first and the report last. Each part says which one it is, so you can paste them into a chat in order. Parts are named `bundle.part-1-of-3.md`.

## What the output looks like

```text
# myproject

> Bundled by ctxdump 1.3.0 · 24 of 31 files with content · ~11,578 tokens
>
> A marker such as `...  # 24 lines` or `{ /* ... 24 lines */ }` stands for a function body that was left out to save space.

## Directory tree

    src/
      engine.py  [light · ~240 tok]
    tests/
      test_core.py  [tree only]
    README.md  [88 lines, content omitted: likely docs]

## Files

### `src/engine.py`

*light · ~240 tokens · 12 lines omitted*

    (the file, in one fenced code block)

## Report

- Lines omitted from stripped bodies or removed items: 353
- 2 docs files listed without content (`--with-docs` to include them)
- No warnings.
```

Every file is a heading followed by one fenced code block, so any viewer that renders Markdown puts a copy button on each file, and the same text reads well in a plain editor.

## Which files are included

ctxdump asks git (`git ls-files`) which files belong to the project, so your `.gitignore` is respected exactly. Outside a git repository, or without git installed, it reads `.gitignore` files itself. It always skips folders like `node_modules`, `.venv`, `dist`, `build` and `target`, lock files, images, archives and other binaries.

Files without a supported language fall into three groups:

- **Manifests** (`pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `pom.xml`, `CMakeLists.txt`, `Dockerfile`, `requirements*.txt`, …) are shown in full, because the dependency list is cheap and very informative.
- **Docs** (`README*`, `LICENSE*`, `CHANGELOG*`, `*.md`, `*.rst`, `*.txt`, anything under `docs/`) are listed with their line count and the note "likely docs". Turn them on with `--with-docs` or by ticking them in the browser.
- **Everything else** (JSON data, HTML, SQL, …) is listed with its line count and "unsupported file type". Turn it on with `--with-other`.

Files over 1 MB are listed but never read.

## Privacy and security

ctxdump never sends your code anywhere. It makes no network requests of its own and has no telemetry. The browser interface is served by your own computer, and the page loads nothing from the internet.

Because the local server can read your files, it is locked down:

- It listens on `127.0.0.1` only, on a random port, unless you explicitly choose otherwise.
- You get in through a **one-time link** whose secret is in the part of the URL after `#`, which browsers never send to servers. The page trades it for a per-tab session token that must accompany every request.
- Requests are refused if the `Host` or `Origin` is not ours (this blocks other websites and DNS-rebinding tricks), and no cross-origin access is ever allowed.
- Files are only read from inside the folder you opened, saving never overwrites without a flag, and file names are validated.
- The page runs under a strict content security policy: no inline scripts, no inline styles, and file contents are only ever inserted as text.
- The server stops by itself after 30 idle minutes (`--idle-timeout`).

Preferences (theme, recent folders, last save folder) are stored in `%APPDATA%\ctxdump` on Windows, `~/Library/Application Support/ctxdump` on macOS, and `~/.config/ctxdump` on Linux.

## Known limitations

- **Level 3 does not drop private fields**, only private functions, methods and classes (Kotlin properties are the exception). Deleting every member of a class can leave an empty shell.
- **`.h` files are parsed as C++.** A C header that uses C++ keywords as names will fail to parse and is shown unchanged, with a warning.
- **Macros** can hide code structure in C and C++; unusual syntax some grammars reject (some Flow or experimental syntax) falls back to the unchanged file.
- **`.gitignore` outside a git repository** handles `!pattern` within a file but not across several files.
- **Token counts are estimates.** Different models count differently.
- **Network mode is plain HTTP.**
- **The Windows app is not code-signed**, so SmartScreen warns on first run.
- Nothing remembers a project's choices between sessions yet; settings made in the page live as long as the tab. Put what you want to keep in `.ctxdump.toml`.

## Troubleshooting

**"grammar missing, pip install tree-sitter-…" in the report.** A language package isn't installed. Reinstall with `pip install .`.

**Clipboard doesn't work from the command line (Linux).** Install one of `wl-clipboard`, `xclip` or `xsel`. In the browser interface, if the browser refuses, ctxdump shows a box with the text selected so you can copy it yourself.

**The "Choose folder" button is missing.** The native folder dialog needs a desktop session and one of: Tk (included with the standard Python installers on Windows and macOS), `zenity` or `kdialog` on Linux. Without one, use the path box or the in-page folder browser.

**The link says it has expired.** Links work once. Start ctxdump again, or use **Duplicate tab** / **New blank tab** in Settings from a tab that is already open.

**It's slow on a huge repository.** The first measurement renders every file; later changes only re-render what changed. Use `--rule` or untick folders you don't need, and check `--stats` to see where the tokens are.

**Windows says "Windows protected your PC".** See [Install](#windows-app-recommended-for-most-people).

**The app does not open anything, or just stops.** The desktop app has no window, so an error would be invisible; if startup fails it shows a small error box. For more detail, start ctxdump from a terminal (`ctxdump.exe`, or the Python command), or turn on **Write a log file** in Settings once it runs.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests cover each language (golden files in `tests/golden`), the rules and budget logic, the API, and the server's security rules over real HTTP. If you change how a language is stripped on purpose, regenerate the golden files and read the diff before committing:

```bash
pytest --update-golden
```

**Layout**

```text
src/ctxdump/
  languages.py    one table entry per language (grammar, function nodes, privacy rule)
  engine.py       the tree-sitter pass that strips bodies and removes private items
  core.py         builds each file's entry; classifies docs, manifests and others
  config.py       levels, rules, .ctxdump.toml
  walker.py       finds files (git, or .gitignore via pathspec)
  budget.py       lowering detail to fit; split.py cuts a bundle into parts
  render.py       the bundle text
  api.py          one workspace per browser tab; jobs.py runs slow work in the background
  server.py       the local web server and its security checks; picker.py the folder dialog
  web/            the browser interface (plain HTML, CSS and JavaScript, no build step)
packaging/        Windows app, installer and build script
```

**Adding a language** is mostly one entry in `languages.py`: the grammar package, which tree-sitter nodes are functions, how to tell private from public. Add the package to `pyproject.toml`, a fixture to `tests/fixtures`, and run `pytest --update-golden`. The Windows build picks the grammar up automatically.

**Building the Windows app** needs Windows and (for the installer) Inno Setup:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

Pushing a tag such as `v1.0.0` builds both downloads on GitHub and attaches them to the release.

## License

ctxdump is released under the [MIT License](LICENSE). The components it uses, and their licenses,
are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).