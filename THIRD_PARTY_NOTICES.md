# Third-party notices

ctxdump is released under the MIT License (see `LICENSE`). It uses the following
components. Each keeps its own license, and the Windows app ships their full texts in
`THIRD_PARTY_LICENSES.txt`.

| Component | Used for | License |
|---|---|---|
| [tree-sitter](https://github.com/tree-sitter/py-tree-sitter) | parsing source code | MIT |
| tree-sitter grammars for Python, Go, Java, Rust, JavaScript, TypeScript, Kotlin, C and C++ | one parser per language | MIT |
| [pathspec](https://github.com/cpburnz/python-pathspec) | reading `.gitignore` files when git is not available | MPL-2.0 |
| [Python](https://www.python.org/) (bundled in the Windows app, including Tk) | runtime | PSF License |

`pathspec` is used unmodified. Under the MPL-2.0 its source code is available at the address
above. The Windows app is built with [PyInstaller](https://pyinstaller.org/), which is not
included in it.