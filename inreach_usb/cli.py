"""inreach-usb — new tracks from a Garmin inReach over USB, as GPX in ~/inReach-tracks."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import getpass
import json
import os
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from . import __version__, fit, i18n, launchd, notify, sync, telegram, track
from .config import Config
from .i18n import t
from .track import Track


def main(argv: list[str] | None = None, cfg: Config | None = None) -> int:
    cfg = cfg or Config()
    i18n.use(i18n.saved(cfg))
    parser = argparse.ArgumentParser(prog="inreach-usb", description=t("about"))
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help=t("help_run"))
    run.add_argument("--quiet", action="store_true", help=t("help_quiet"))
    commands.add_parser("status", help=t("help_status"))
    commands.add_parser("convert", help=t("help_convert"))
    install = commands.add_parser("install", help=t("help_install"))
    install.add_argument("--lang", choices=i18n.LANGUAGES, help=t("help_lang"))
    commands.add_parser("uninstall", help=t("help_uninstall"))
    sending = commands.add_parser("telegram", help=t("help_telegram"))
    sending.add_argument("switch", choices=("on", "off"))
    sending.add_argument("--chat", type=int, metavar="ID", help=t("help_chat"))
    args = parser.parse_args(argv)
    if args.command == "run":
        return cmd_run(cfg, args.quiet)
    if args.command == "install":
        return cmd_install(cfg, args.lang)
    if args.command == "telegram":
        if args.switch == "off":
            return cmd_telegram_off(cfg)
        if args.chat is None:
            sending.error("--chat ID")
        return cmd_telegram_on(cfg, args.chat)
    return {"status": cmd_status, "convert": cmd_convert, "uninstall": cmd_uninstall}[args.command](cfg)


def cmd_run(cfg: Config, quiet: bool = False) -> int:
    device = sync.find_device(cfg)
    if device is None and not quiet:
        print(t("no_device"))
    if device is None and telegram.chat(cfg) is None:
        return 0
    with _alone(cfg):
        code = _pull(cfg, device, quiet) if device else 0
        return max(code, _send(cfg, quiet))  # last: the owner already knows what arrived


@contextlib.contextmanager
def _alone(cfg: Config) -> Iterator[None]:
    """launchd and a hand run at once: one after the other."""
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.state_dir / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _pull(cfg: Config, device: Path, quiet: bool) -> int:
    """Keeps in state.json: `unsaid` — copies not announced yet, `problems` — what is wrong as of the last run,
    `said` — what the owner has already been told during this connection, `unsent` — copies for Telegram."""
    state = load_state(cfg)
    connection = connection_id(device)
    result = sync.Result()
    finished = False

    def queue(stem: str, kind: str, digest: str) -> None:
        """For Telegram, before the copy is in place: a run that stops after that will not find the track new again."""
        waiting = state.get("unsent", {})
        old = waiting.get(stem)
        entry = {"kind": kind, "digest": digest}
        if old:  # one that never went is still new, and goes as it was when the new copy does not take its place
            entry = {"kind": old["kind"], "digest": digest, "before": [*old.get("before", []), old["digest"]]}
        state["unsent"] = {**waiting, stem: entry}
        if not save_state(cfg, state):
            state["unsent"] = waiting
            raise sync.CopyError(t("not_saved"))

    try:
        sync.pull(cfg, device, result, queue if telegram.chat(cfg) is not None else None)
        finished = True
    except PermissionError:
        finished = True
        result.problems.insert(0, t("no_access"))
    except OSError as e:
        finished = True
        result.problems.insert(0, t("interrupted", why=e.strerror))
    finally:  # before anything is shown: a run stopped from here on loses neither a copy nor a refusal
        state["unsaid"] = {**state.get("unsaid", {}), **result.copied}
        result.problems = list(dict.fromkeys(result.problems))
        at = datetime.now().isoformat(timespec="seconds")
        if result.copied:
            state["last_copy"] = at
        if finished:  # a run stopped by hand has checked nothing: what the last one found still stands
            state |= {"problems": list(result.problems), "last_run": at}
        if not save_state(cfg, state) and t("not_saved") not in result.problems:
            result.problems.append(t("not_saved"))
    arrived = [stem for stem, kind in result.copied.items() if kind == sync.NEW]
    if arrived and not notify.reveal(cfg.tracks / f"{max(arrived)}.gpx"):  # names are dates: the newest
        log(t("folder_not_opened"))
    new, changed, wrong = describe(cfg, state["unsaid"])
    problems = result.problems + wrong
    title, text = notify.summary(new, changed, problems)
    said = state.get("said", {})
    same = bool(connection) and said.get("connection") == connection
    known = [i18n.retell(p) for p in said.get("problems", [])] if same else []
    # launchd calls on every mount of any disk: with nothing new to say, speak once per connection
    if state["unsaid"] or not same or not set(problems) <= set(known):
        log(title.removeprefix(f"{notify.TITLE}: ") + "".join(f"; {p}" for p in problems))
        if notify.send(title, text):
            state["unsaid"] = {}
            state["said"] = {"connection": connection, "problems": list(dict.fromkeys([*known, *problems]))}
            save_state(cfg, state)
        else:
            log(t("not_shown"))
    if not quiet:
        print(f"{title}\n{text}")
    return 1 if problems else 0


def _send(cfg: Config, quiet: bool) -> int:
    """Sends what `unsent` holds. `refused` — why Telegram does not take it, and whether the owner has been told."""
    chat, state = telegram.chat(cfg), load_state(cfg)
    waiting = state.get("unsent")
    if chat is None or not waiting:
        return 0
    if not save_state(cfg, state):  # what has gone could not be struck off, and would go again at every run
        log(t("not_saved"))
        return 1
    sent, code = 0, 0
    try:
        for stem, queued in sorted(waiting.items()):
            try:
                data = (cfg.originals / f"{stem}.fit").read_bytes()
                if sync.digest(data) not in (queued["digest"], *queued.get("before", [])):
                    # the new copy did not take its place, and the old one was not waiting: the next run copies again
                    continue
                made = track.build(stem, fit.read(data))
            except (FileNotFoundError, fit.FitError):  # removed by the owner, or no track at all: that has been said
                made = None
            except OSError as e:
                log(f"{stem}: {e.strerror}")
                code = 1
                continue
            if made and made.points:
                caption = notify.caption(made, updated=queued["kind"] == sync.CHANGED)
                telegram.send(telegram.token(), chat, f"{stem}.gpx", track.gpx(made).encode(), caption)
                sent += 1
            del waiting[stem]
            state.pop("refused", None)
            if not save_state(cfg, state):
                log(t("not_saved"))
                code = 1
                break
    except telegram.Offline:
        _say(t("send_later", n=len(waiting)), quiet)
    except telegram.Refused as e:
        code, before = 1, state.get("refused", {})
        told = before.get("told", False) and i18n.retell(before.get("why", "")) == str(e)
        if not told:
            log(f"{t('title_refused')}: {e}")
            told = notify.send(f"{notify.TITLE}: {t('title_refused')}", f"⚠️ {e}")
        state["refused"] = {"why": str(e), "told": told}
        save_state(cfg, state)
    if sent:
        _say(t("sent", n=sent), quiet)
    return code


def _say(line: str, quiet: bool) -> None:
    if quiet:
        log(line)
    else:
        print(line)


def connection_id(device: Path) -> list[int]:
    """Changes with every mount: a FAT root has no date of its own, macOS shows the time of the mount."""
    try:
        root = os.stat(device.parent.parent)
    except OSError:
        return []
    return [root.st_dev, int(root.st_mtime)]


def describe(cfg: Config, copied: dict[str, str]) -> tuple[list[Track], list[Track], list[str]]:
    """(new, changed, what is wrong with them), read from our own copies."""
    new, changed, problems = [], [], []
    for stem, kind in sorted(copied.items()):
        try:
            made = track.build(stem, fit.read((cfg.originals / f"{stem}.fit").read_bytes()))
        except fit.FitError:
            problems.append(t("not_a_track", name=stem))
            continue
        except OSError:  # the owner has removed the copy before it was announced
            continue
        (new if kind == sync.NEW else changed).append(made)
        if not made.complete:
            problems.append(t("broken_gpx", name=stem))
    return new, changed, problems


def cmd_status(cfg: Config) -> int:
    state = load_state(cfg)
    agent = launchd.plist_path(cfg).exists() and launchd.loaded()
    print(t("agent_on" if agent else "agent_off"))
    print(t("device_on" if sync.find_device(cfg) else "device_off"))
    originals = sorted(cfg.originals.glob("*.fit"))
    print(t("tracks", n=len(originals), folder=cfg.tracks))
    for i, path in enumerate(originals):
        line = _line(path)
        if i >= len(originals) - 5 or t("broken") in line or t("unreadable") in line:
            print(f"          {line}")
    missing = [p.stem for p in originals if not (cfg.tracks / f"{p.stem}.gpx").exists()]
    if missing:
        print(t("without_gpx", names=", ".join(missing)))
    print(t("last_copy", at=state.get("last_copy", t("never"))))
    print(t("last_run", at=state.get("last_run", t("never"))))
    sending = telegram.chat(cfg) is not None
    print(t("sending_on" if sending else "sending_off"))
    if sending and state.get("unsent"):
        print(t("unsent", names=", ".join(sorted(state["unsent"]))))
    if sending and state.get("refused"):
        print(f"⚠️  {t('title_refused')}: {i18n.retell(state['refused']['why'])}")
    for problem in state.get("problems", []):
        print(f"⚠️  {i18n.retell(problem)}")
    return 0 if agent else 1


def _line(path: Path) -> str:
    try:
        made = track.build(path.stem, fit.read(path.read_bytes()))
    except (OSError, fit.FitError) as e:
        return f"{path.stem}  {t('unreadable')}: {e}"
    sparse = t("sparse_share", share=f"{made.sparse_share:.0%}") if made.sparse else ""
    broken = "" if made.complete else f"  ⚠️ {t('broken')}"
    line = t(
        "track_line", name=made.name, km=f"{notify.km(made.metres):>9}", points=made.points, parts=len(made.segments)
    )
    return line + sparse + broken


def cmd_convert(cfg: Config) -> int:
    bad = 0
    for path in sorted(cfg.originals.glob("*.fit")):
        try:
            sync.convert(cfg, path)
        except (OSError, fit.FitError) as e:
            bad += 1
            print(f"{path.stem}  {t('unreadable')}: {e}")
        else:
            print(_line(path))
    return 1 if bad else 0


def cmd_install(cfg: Config, lang: str | None = None) -> int:
    if lang:
        i18n.save(cfg, lang)
        i18n.use(lang)
    launchd.install(cfg)
    print(t("installed", path=launchd.plist_path(cfg)))
    return 0


def cmd_telegram_on(cfg: Config, chat: int) -> int:
    token = getpass.getpass(t("ask_token")) if sys.stdin.isatty() else sys.stdin.readline()
    with _alone(cfg):
        before = telegram.chat(cfg)
        try:
            # a queue left from an earlier time must not go now: only what is copied from here on does
            if before is None and not _forget_queue(cfg):
                raise telegram.Refused(t("not_saved"))
            bot = telegram.turn_on(cfg, token.strip(), chat)
        except (telegram.Refused, telegram.Offline) as e:
            why = e if isinstance(e, telegram.Refused) else t("no_answer")
            print(t("not_turned_on" if before is None else "not_changed", why=why))
            return 1
        print(t("turned_on", bot=bot))  # before the agent: launchd may refuse it, and this is done all the same
        _refresh_agent(cfg)
    return 0


def cmd_telegram_off(cfg: Config) -> int:
    with _alone(cfg):
        gone = telegram.turn_off(cfg)
        _forget_queue(cfg)
        print(t("turned_off" if gone else "token_left"))
        _refresh_agent(cfg)
    return 0 if gone else 1


def _forget_queue(cfg: Config) -> bool:
    state = load_state(cfg)
    left = {k: v for k, v in state.items() if k not in ("unsent", "refused")}
    return left == state or save_state(cfg, left)


def _refresh_agent(cfg: Config) -> None:
    """Its schedule depends on whether sending is on (launchd.build).

    Only under `_alone`: a new schedule stops the agent, and a run must not be cut off in the middle.
    """
    if launchd.plist_path(cfg).exists():
        launchd.install(cfg)


def cmd_uninstall(cfg: Config) -> int:
    with _alone(cfg):
        gone = telegram.turn_off(cfg)  # a token may be there without a chat
        _forget_queue(cfg)
        if not gone:
            print(t("token_left"))
        print(t("removed" if launchd.uninstall(cfg) else "was_not_installed"))
    return 0 if gone else 1


def log(line: str) -> None:
    """launchd sends this to ~/Library/Logs/inreach-usb.log. Counts and file names, never a position.

    A full disk must not stop the run here: the notification comes after the log.
    """
    with contextlib.suppress(OSError):
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)


def load_state(cfg: Config) -> dict:
    try:
        state = json.loads((cfg.state_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save_state(cfg: Config, state: dict) -> bool:
    """False when the disk refuses, a full one for example: the owner must still get the notification."""
    temporary = cfg.state_dir / ".state.json.tmp"
    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, cfg.state_dir / "state.json")
    except OSError:
        return False
    return True
