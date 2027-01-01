"""The LaunchAgent: launchd starts `inreach-usb run` on every mount of a disk.

While sending to Telegram is on, every half an hour too: a track that had no internet waits for it.
"""

from __future__ import annotations

import os
import plistlib
import subprocess
import time
from pathlib import Path

from . import telegram
from .config import Config

LABEL = "tech.morgunov.inreach-usb"
RETRY = 30 * 60
SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "inreach-usb"


def plist_path(cfg: Config) -> Path:
    return cfg.home / "Library/LaunchAgents" / f"{LABEL}.plist"


def link_path(cfg: Config) -> Path:
    return cfg.home / ".local/bin/inreach-usb"


def build(cfg: Config, script: Path = SCRIPT) -> dict:
    often = {"StartInterval": RETRY} if telegram.chat(cfg) is not None else {}
    return often | {
        "Label": LABEL,
        "ProgramArguments": [str(script), "run", "--quiet"],
        "StartOnMount": True,
        # a device connected before the login mounts with nobody to notice
        "RunAtLoad": True,
        "StandardOutPath": str(cfg.log),
        "StandardErrorPath": str(cfg.log),
    }


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True)


def loaded() -> bool:
    return _launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0


def install(cfg: Config, script: Path = SCRIPT) -> None:
    target, link = plist_path(cfg), link_path(cfg)
    for folder in (target.parent, link.parent, cfg.log.parent):
        folder.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or not link.exists():
        link.unlink(missing_ok=True)
        link.symlink_to(script)
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    with target.open("wb") as fh:
        plistlib.dump(build(cfg, script), fh)
    for _ in range(20):  # bootout returns before the job is gone, and bootstrap is refused until it is
        done = _launchctl("bootstrap", f"gui/{os.getuid()}", str(target))
        if done.returncode == 0:
            return
        time.sleep(0.5)
    raise SystemExit(f"launchctl bootstrap: {done.stderr.strip()}")


def uninstall(cfg: Config, script: Path = SCRIPT) -> bool:
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    link = link_path(cfg)
    if link.is_symlink() and link.resolve() == script.resolve():
        link.unlink()
    target = plist_path(cfg)
    existed = target.exists()
    target.unlink(missing_ok=True)
    return existed
