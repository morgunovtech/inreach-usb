# CLAUDE.md

General rules for every project (branches and PRs, worktrees, no twins, repos in `~`, secrets) live in `~/CLAUDE.md`. This file holds only what is specific to this project. What the tool does: `README.md`.

## Commands

- Run: `inreach-usb <command>` (`~/.local/bin/inreach-usb` → `bin/inreach-usb`); `inreach-usb status` shows the agent, the device and the last tracks.
- Test / lint (the same as CI): `ruff check . && ruff format --check . && python -m unittest discover -s tests -t . -v`

## Deploy

None: the LaunchAgent `tech.morgunov.inreach-usb` runs `bin/inreach-usb run` from this clone on `main`. A merge plus `git pull` here is the release; a change in `launchd.py` also needs `inreach-usb install`. Verify with `inreach-usb status` and `~/Library/Logs/inreach-usb.log`.

## Conventions

- Standard library only (Python 3.12+). A new dependency needs a reason in the PR.
- The device is read-only: never write, rename, touch or delete anything under `/Volumes`.
- The tracks are the owner's movements: no real track, position or file from `~/inReach-tracks` in the repository, a test, a log, a PR or a report. Tests build synthetic FIT files with made-up positions (`tests/helpers.py`).
- Nothing is sent anywhere until the owner runs `inreach-usb telegram on`, and then only new tracks, only to their private chat (a group is refused), only to `api.telegram.org`, only from `inreach_usb/telegram.py`. The bot's token is in the Keychain: never in a file, an argument of a process, the log or an error. An agent does not type it in: the owner runs the command.
- A good copy is never lost: a changed recording moves the old copy to `fit/replaced/`, a damaged one does not replace it.
- macOS ties the access to removable disks to the Python binary of one Homebrew version, whatever starts it (checked in the `tccd` log, 2026-12-19): after a Python update it asks again. A refusal must stay visible to the owner (the text `no_access`).
- A change in `fit.py` or `track.py` that affects the GPX: run `inreach-usb convert` after the merge.
- What a person sees (notifications, command output) is in `inreach_usb/i18n.py`, English and Russian under one key; no such text anywhere else. A problem kept in `state.json` is listed in `PROBLEMS` there, so that it is shown in the present language. English is the default, `install --lang ru` keeps Russian (this Mac's choice). README.md and README.ru.md say the same. Code and comments are in English.

## Outside the repo

Keep the "What it creates outside the repo" table in README.md current whenever the project gains a bot, key, server, DNS record or hosted project.
