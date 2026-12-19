# Changelog

## 0.1.0 — 2026-12-19

First version.

- A LaunchAgent runs on every mount of a disk: when it is the inReach (`GARMIN/Activities`), new and changed recordings are copied to `~/inReach-tracks/fit`, each copy is compared with the original, and converted to GPX. The device is only read; a second connection copies nothing.
- FIT → GPX on the standard library, with the CRC check; a pause longer than 30 minutes starts a new `<trkseg>`.
- A macOS notification: how many tracks, dates, kilometres; a line of its own for a sparse track and for what went wrong.
- With a new track the folder opens in Finder, the newest track selected: seen under Do Not Disturb too.
- A longer recording replaces its copy and the old one is kept in `fit/replaced/`; a damaged file never replaces a good copy.
- Commands: `run`, `status`, `convert`, `install`, `uninstall`.
