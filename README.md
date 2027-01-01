# inreach-usb

Copies new tracks from a Garmin inReach over USB to the Mac and converts them to GPX. Plug the device in: the new recordings appear in `~/inReach-tracks`, the folder opens in Finder, and a notification says how many there are, their dates and kilometres. No Garmin apps, no account. Nothing is sent anywhere, unless you turn on [sending to your own Telegram](#to-your-telegram).

**Status:** v0.3.0 (sending to Telegram is new and not yet seen on a real trip), in the author's own use with an inReach Mini 2 since December 2026 · **License:** [MIT](LICENSE) · **Русская версия:** [README.ru.md](README.ru.md)

Python 3.12+ and its standard library only. The tool reads the device and never writes to it.

## What you need

- A Mac with Python 3.12 or newer (`brew install python`).
- A Garmin inReach that shows up as a disk: on the device set the USB mode to **Mass Storage** (USB Mode). The Mac then has a disk called `GARMIN` with recordings in `GARMIN/Activities/YYYY-MM-DD-hh-mm-ss.fit`. In the Garmin mode there is no disk and nothing to copy. Tested with the inReach Mini 2 only.

## Install

```bash
git clone https://github.com/morgunovtech/inreach-usb.git ~/inreach-usb
```

```bash
~/inreach-usb/bin/inreach-usb install
```

`install --lang ru` switches the notifications and commands to Russian, `--lang en` back; the choice is kept.

At the first connection macOS asks whether `python3…` may use files on a removable volume: allow it. The permission belongs to one version of Python, so after a Homebrew update of Python the question comes again, and until it is answered the tracks wait. Refused by accident: System Settings → Privacy & Security → Files & Folders.

The folder of the clone cannot be `~/inreach-tracks`: a Mac's disk ignores case, and that is the same folder as `~/inReach-tracks`.

## What happens when you connect the device

1. The LaunchAgent `tech.morgunov.inreach-usb` starts whenever a disk appears on the Mac (`StartOnMount`) and at login (with [Telegram](#to-your-telegram) on, every half an hour too). No `/Volumes/GARMIN/GARMIN/Activities` — it leaves at once.
2. It copies into `~/inReach-tracks/fit` the recordings that are not there or have changed. A copy is compared with the original byte by byte before it takes its place.
3. It converts each into `~/inReach-tracks/<name>.gpx`. A pause longer than 30 minutes splits the track into parts (`<trkseg>`): the two ends of a pause are not joined by a straight line.
4. With a new track it opens `~/inReach-tracks` in Finder and selects the newest.
5. It shows a notification; when there is nothing new it says so, once per connection. The notification comes from Script Editor. Under Do Not Disturb it goes straight to Notification Center; to see the banner, allow Script Editor in that Focus (System Settings → Focus).

macOS itself puts a service folder `.fseventsd` on any disk it mounts; that is the system, not this tool.

- **Duplicates.** There is no list of what was copied: contents are compared. Connecting again adds nothing. What you delete from the device stays in the folder; what you delete from the folder but not from the device comes back.
- **A recording has grown:** the copy and the GPX are replaced, the earlier copy goes to `fit/replaced/`.
- **A recording on the device is damaged now** and the copy is whole: the copy stays, the notification warns you.
- **A sparse track.** The device may write a point only every few minutes, and the map then shows straight lines instead of the road. When 25 % of the way or more lies between points over a minute apart, the notification has a line of its own, “⚠️ Sparse track”: check the recording interval on the device. Pauses and stops do not count.
- **Kilometres** are the device's own; without its summary, the sum over the points.

## Where the tracks are and how to open them

Everything is in `~/inReach-tracks` (Finder: Go → Go to Folder, ⇧⌘G). The `.gpx` files are for viewing, named by the date and time of the start; `fit/` holds the device's own recordings.

macOS has no app of its own for GPX. These work:

- **[gpx.studio](https://gpx.studio/app)** — a website, nothing to install: drag the `.gpx` files into the window. It shows the map, the elevation profile and the parts of a track. By the site's own description the files stay in the browser.
- **Google Earth Pro** — an app, `brew install --cask google-earth-pro`, then File → Open.

Both load the map from the internet, so its provider sees which area you look at.

## To your Telegram

Off until you turn it on. Then every new track also comes as a GPX file to your private chat with your own Telegram bot, with its date, times and kilometres. If you run [inreach-telegram](https://github.com/morgunovtech/inreach-telegram), take the same bot: after a trip it sends a rough track from the satellite points, and this tool adds the detailed one when you plug the device in.

You need a bot (from [@BotFather](https://t.me/BotFather); press Start in your chat with it) and your numeric Telegram id. Telegram Desktop shows the id in your profile after Settings → Advanced → Experimental settings → Show Peer IDs in Profile.

```bash
inreach-usb telegram on --chat 123456789
```

It asks for the bot's token, checks both with Telegram and keeps the token in the macOS Keychain. A group is refused: a track shows where you live.

- Only what is copied from then on is sent; the tracks you already have stay on the Mac.
- No internet, or Telegram is down: the track waits, and the agent tries again every half an hour, without the device.
- A recording that has changed on the device is sent again and marked as updated.
- Telegram refuses (the token was revoked, the bot is blocked): one notification, a line in `inreach-usb status`, and the track waits. Run `telegram on` again.
- An answer lost on the way from Telegram can bring the same file twice.

`inreach-usb telegram off` stops it and removes the token. The files already sent stay in the chat until you delete them there.

## Commands

`install` links the command into `~/.local/bin`. If `inreach-usb` is not found, that folder is not in your `PATH` yet; add it and open a new terminal:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zprofile
```

```bash
inreach-usb status      # is the agent installed, is the device connected, the last tracks
inreach-usb run         # copy now, without waiting for a connection
inreach-usb convert     # make every GPX again from fit/
inreach-usb telegram on --chat ID   # send new tracks to your private chat; `telegram off` stops it
inreach-usb install     # install the agent and the command (again after a change in launchd.py)
inreach-usb uninstall   # remove the agent and the command; the tracks stay
```

The log is `~/Library/Logs/inreach-usb.log`: numbers and file names, no positions.

**Updating:** the agent runs from the clone, so `git -C ~/inreach-usb pull` is the update; nothing updates by itself.

## Privacy

Tracks are personal movements. They stay in `~/inReach-tracks` on this Mac and never get into the repository; the positions in the tests are made up.

The tool goes to the network only when you have turned Telegram on, and only to `api.telegram.org`. Telegram then keeps the files, with the start and the end of every track, and chats with bots are not end-to-end encrypted. The token is in your login Keychain, readable by programs you run, like any item made with `security`.

## Checks

The tests need Python only; `ruff` comes from `requirements-dev.txt` (`brew install ruff` does too).

```bash
ruff check . && ruff format --check . && python3 -m unittest discover -s tests -t .
```

## What it creates outside the repo

| What | Where | How to remove |
|---|---|---|
| The LaunchAgent `tech.morgunov.inreach-usb` | `~/Library/LaunchAgents/tech.morgunov.inreach-usb.plist` | `inreach-usb uninstall` |
| The link to the command | `~/.local/bin/inreach-usb` | `inreach-usb uninstall` |
| With Telegram on: the bot's token, and the tracks sent | the login Keychain, item `inreach-usb`; your chat with the bot | `inreach-usb telegram off` (`uninstall` does it too); delete the messages in the chat |
| State, the choice of language, the chat's id and the log | `~/Library/Application Support/inreach-usb/`, `~/Library/Logs/inreach-usb.log` | delete |
| Access to removable volumes, when macOS asked for it | System Settings → Privacy & Security → Files & Folders | switch off |
| The tracks | `~/inReach-tracks` | delete the folder (these are all the copies) |
| SonarQube Cloud: the project `morgunovtech_inreach-tracks` (automatic analysis, no token here) and its GitHub App on this repository | sonarcloud.io; GitHub → Settings → Applications | delete the project on sonarcloud.io, remove the repository from the app's installation |

Then delete the clone.

Not affiliated with Garmin. Garmin and inReach are trademarks of Garmin Ltd.

---
Built by [Semyon Morgunov](https://s.morgunov.tech) with Claude Code as pair programmer.
