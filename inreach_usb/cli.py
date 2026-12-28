"""inreach-usb — new tracks from a Garmin inReach over USB, as GPX in ~/inReach-tracks."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
from datetime import datetime
from pathlib import Path

from . import __version__, fit, i18n, launchd, notify, sync, track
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
    args = parser.parse_args(argv)
    if args.command == "run":
        return cmd_run(cfg, args.quiet)
    if args.command == "install":
        return cmd_install(cfg, args.lang)
    return {"status": cmd_status, "convert": cmd_convert, "uninstall": cmd_uninstall}[args.command](cfg)


def cmd_run(cfg: Config, quiet: bool = False) -> int:
    device = sync.find_device(cfg)
    if device is None:
        if not quiet:
            print(t("no_device"))
        return 0
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.state_dir / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # launchd and a hand run at once: one after the other
        return _pull(cfg, device, quiet)


def _pull(cfg: Config, device: Path, quiet: bool) -> int:
    """Keeps in state.json: `unsaid` — copies not announced yet, `problems` — what is wrong as of the last run,
    `said` — what the owner has already been told during this connection."""
    state = load_state(cfg)
    connection = connection_id(device)
    result = sync.Result()
    finished = False
    try:
        sync.pull(cfg, device, result)
        finished = True
    except PermissionError:
        finished = True
        result.problems.insert(0, t("no_access"))
    except OSError as e:
        finished = True
        result.problems.insert(0, t("interrupted", why=e.strerror))
    finally:  # before anything is shown: a run stopped from here on loses neither a copy nor a refusal
        state["unsaid"] = {**state.get("unsaid", {}), **result.copied}
        at = datetime.now().isoformat(timespec="seconds")
        if result.copied:
            state["last_copy"] = at
        if finished:  # a run stopped by hand has checked nothing: what the last one found still stands
            state |= {"problems": list(result.problems), "last_run": at}
        if not save_state(cfg, state):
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


def cmd_uninstall(cfg: Config) -> int:
    print(t("removed" if launchd.uninstall(cfg) else "was_not_installed"))
    return 0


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
