# Changelog

## 1.1.0

- The theme is a toggle button instead of a dropdown; "Match my system theme" moved to Settings.
- Quit in Settings is now a dropdown: close this tab, the other tabs, or all tabs. Closing the last tab stops ctxdump.
- Visible tabs check in periodically, so a tab closed from elsewhere finds out promptly.

## 1.0.0

First release.

- Ten languages: Python, Go, Java, Rust, JavaScript, TypeScript, TSX, Kotlin, C, C++.
- Five detail levels, per-path rules and `.ctxdump.toml`.
- Token budgets (trim detail) and splitting into parts.
- Browser interface: file tree with tri-state tick boxes, previews of each file and of the final output, budget meter, copy and save, light/dark theme, independent tabs.
- Command line with the same options, `--stats`, `--clipboard`.
- Windows app and installer.