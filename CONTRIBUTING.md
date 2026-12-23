# Contributing

Thanks for helping. A few things keep plsync dependable:

1. **Open an issue first** for anything larger than a fix, so we agree on the idea.
2. **Tests:** every change comes with tests; `python -m pytest` must pass without
   network access (use the fakes in `tests/`).
3. **Database changes** go through a new schema version in `plsync/sync/db.py`
   (`SCHEMA_VERSION`, a `SCHEMA_Vn_TABLES` block, `_add_columns`); old databases must
   migrate.
4. **Never** use the Spotify Web API, and keep requests to public services polite
   (rate limits, a real User-Agent).
5. **Your own files are sacred:** code that deletes or changes music must only touch
   files plsync downloaded (`managed = 1`) and stay inside the library folder.
6. **UI:** plain ES modules, no build step. Check it with `python scripts/dev_ui.py`
   at desktop width and at 375 px.
7. **Texts:** short, plain words; say what happens and what the user can do. No
   wording that encourages downloading music without the right to.
8. Before a pull request: `python scripts/scan_private.py` (no personal data or secrets).

Plugins don't need to live in this repository: see [docs/plugins.md](docs/plugins.md).

**The Android app** has its own guide: [clients/android/README.md](clients/android/README.md). You can change it with
Android Studio alone, without a server and without Rust.

By contributing you agree that your contribution is licensed under GPL-3.0-or-later.
plsync does not endorse piracy; see the [Disclaimer](README.md#disclaimer).
