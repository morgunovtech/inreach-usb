# Changelog

## Next

- A waiting track is sent even when its longer version could not be copied.
- `telegram on` that fails halfway in the Keychain puts the earlier token back.

## 0.3.0 — 2027-01-02

- New tracks can also come to your private chat with your own Telegram bot, as GPX files with the date, times and kilometres: `inreach-usb telegram on --chat ID`. Off until you turn it on; `telegram off` and `uninstall` remove the token, which is kept in the macOS Keychain.
- A track that could not be sent waits for the internet: with Telegram on, the agent also runs every half an hour.

## 0.2.0 — 2026-12-28

- English: notifications, commands and the README. It is the default; `inreach-usb install --lang ru` switches to Russian and the choice is kept in the state folder. The Russian texts are the same as before.
- MIT licence.

## 0.1.1 — 2026-12-27

- `install` no longer fails when the old LaunchAgent is still going: `launchctl bootout` returns before the job is gone, and the `bootstrap` right after it may be refused. It is tried up to 20 times, 0.5 s apart; when launchd never takes the job, the command fails with launchd's reason, as before.

## 0.1.0 — 2026-12-19

First version.

- A LaunchAgent runs on every mount of a disk: when it is the inReach (`GARMIN/Activities`), new and changed recordings are copied to `~/inReach-tracks/fit`, each copy is compared with the original, and converted to GPX. The device is only read; a second connection copies nothing.
- FIT → GPX on the standard library, with the CRC check; a pause longer than 30 minutes starts a new `<trkseg>`.
- A macOS notification: how many tracks, dates, kilometres; a line of its own for a sparse track and for what went wrong.
- With a new track the folder opens in Finder, the newest track selected: seen under Do Not Disturb too.
- A longer recording replaces its copy and the old one is kept in `fit/replaced/`; a damaged file never replaces a good copy.
- Commands: `run`, `status`, `convert`, `install`, `uninstall`.
