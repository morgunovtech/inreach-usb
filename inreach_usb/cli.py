"""inreach-usb — new tracks from a Garmin inReach over USB, as GPX in ~/inReach-tracks."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from datetime import datetime
from pathlib import Path

from . import __version__, fit, launchd, notify, sync, track
from .config import Config


def main(argv: list[str] | None = None, cfg: Config | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inreach-usb", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="забрать новые треки с подключённого прибора (это запускает LaunchAgent)")
    run.add_argument("--quiet", action="store_true", help="молчать, если прибора нет или нового нет")
    commands.add_parser("status", help="стоит ли агент, подключён ли прибор, что в папке")
    commands.add_parser("convert", help="пересобрать все GPX из fit/ (после правки перевода)")
    commands.add_parser("install", help="поставить LaunchAgent и команду в ~/.local/bin")
    commands.add_parser("uninstall", help="убрать их; треки остаются")
    args = parser.parse_args(argv)
    cfg = cfg or Config()
    if args.command == "run":
        return cmd_run(cfg, args.quiet)
    return {"status": cmd_status, "convert": cmd_convert, "install": cmd_install, "uninstall": cmd_uninstall}[
        args.command
    ](cfg)


def cmd_run(cfg: Config, quiet: bool = False) -> int:
    try:
        device = sync.find_device(cfg)
    except OSError:  # it is there but closed to us: pull() meets the same refusal and says why
        device = cfg.volumes / "GARMIN/GARMIN/Activities"
    if device is None:
        if not quiet:
            print("прибор не подключён (нет /Volumes/GARMIN/GARMIN/Activities)")
        return 0
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.state_dir / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # launchd and a hand run at once: one after the other
        return _pull(cfg, device, quiet)


def _pull(cfg: Config, device: Path, quiet: bool) -> int:
    state = load_state(cfg)
    connection = connection_id(device)
    result = sync.Result()
    try:
        sync.pull(cfg, device, result)
    except PermissionError:
        result.problems.insert(0, notify.NO_ACCESS)
    except OSError as e:
        result.problems.insert(0, f"копирование прервано ({e.strerror}), подключите прибор ещё раз")
    copied = bool(result.new or result.changed)
    # launchd calls on every mount of any disk: with nothing new, speak once per connection
    said = {"connection": connection, "problems": result.problems}
    if copied or state.get("said") != said:
        title, text = notify.summary(result)
        if not notify.send(title, text):
            log("уведомление не показано")
        log(title.removeprefix(f"{notify.TITLE}: ") + "".join(f"; {p}" for p in result.problems))
        if not quiet:
            print(text)
    elif not quiet:
        print("новых треков нет")
    state["said"] = said
    state["last_run"] = datetime.now().isoformat(timespec="seconds")
    if copied:
        state["last_copy"] = state["last_run"]
    save_state(cfg, state)
    return 1 if result.problems else 0


def connection_id(device: Path) -> list[int]:
    """Changes with every mount: a FAT root has no date of its own, macOS shows the time of the mount."""
    try:
        root = os.stat(device.parent.parent)
    except OSError:
        return []
    return [root.st_dev, int(root.st_mtime)]


def cmd_status(cfg: Config) -> int:
    state = load_state(cfg)
    agent = launchd.plist_path(cfg).exists() and launchd.loaded()
    print(f"агент:    {'работает' if agent else 'не установлен (inreach-usb install)'}")
    try:
        device = sync.find_device(cfg)
    except OSError:
        device = None
    print(f"прибор:   {'подключён' if device else 'не подключён'}")
    originals = sorted(cfg.originals.glob("*.fit"))
    print(f"треки:    {len(originals)} в {cfg.tracks}")
    for path in originals[-5:]:
        print(f"          {_line(path)}")
    missing = [p.stem for p in originals if not (cfg.tracks / f"{p.stem}.gpx").exists()]
    if missing:
        print(f"без GPX:  {', '.join(missing)}")
    print(f"забирал:  {state.get('last_copy', 'ещё ни разу')}")
    print(f"проверял: {state.get('last_run', 'ещё ни разу')}")
    for problem in state.get("said", {}).get("problems", []):
        print(f"⚠️  {problem}")
    return 0 if agent else 1


def _line(path: Path) -> str:
    try:
        made = track.build(path.stem, fit.read(path.read_bytes()))
    except (OSError, fit.FitError) as e:
        return f"{path.stem}  не читается: {e}"
    sparse = f"  ⚠️ редкий, {made.sparse_share:.0%} пути прямыми" if made.sparse else ""
    return f"{made.name}  {notify.km(made.metres):>9}  точек {made.points}, частей {len(made.segments)}{sparse}"


def cmd_convert(cfg: Config) -> int:
    bad = 0
    for path in sorted(cfg.originals.glob("*.fit")):
        try:
            sync.convert(cfg, path)
        except (OSError, fit.FitError) as e:
            bad += 1
            print(f"{path.stem}  не читается: {e}")
        else:
            print(_line(path))
    return 1 if bad else 0


def cmd_install(cfg: Config) -> int:
    launchd.install(cfg)
    print(f"агент поставлен: {launchd.plist_path(cfg)}")
    return 0


def cmd_uninstall(cfg: Config) -> int:
    print("агент убран, треки остались" if launchd.uninstall(cfg) else "агент не был установлен")
    return 0


def log(line: str) -> None:
    """launchd sends this to ~/Library/Logs/inreach-usb.log. Counts and file names, never a position."""
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)


def load_state(cfg: Config) -> dict:
    try:
        state = json.loads((cfg.state_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save_state(cfg: Config, state: dict) -> None:
    temporary = cfg.state_dir / ".state.json.tmp"
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, cfg.state_dir / "state.json")
