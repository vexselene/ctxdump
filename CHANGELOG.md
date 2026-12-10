# Changelog

## 1.2.1

- Fix: printing the bundle to the terminal (`-o -`) failed in the desktop app builds.
- Fix: a character the console cannot show is now replaced instead of silently dropping the output.
- Build: the Windows smoke test now reports the real error; macOS builds use currently available runners.

## 1.2.0

- The desktop app runs without a terminal window. Startup failures show a small error box.
- Optional log file (Settings → Write a log file), off by default.
- Background tabs keep the app alive; it stops 15 minutes after the last tab closes.
- Linux (AppImage, tar.gz) and macOS (dmg, zip) apps, with a generated icon on all platforms.
- Fix: git detection failed silently in the windowed Windows app.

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