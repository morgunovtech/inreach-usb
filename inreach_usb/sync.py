"""Device → ~/inReach-tracks: copy what is new, check the copy, convert to GPX.

The device is only ever read: every path under /Volumes is opened for reading,
nothing there is created, renamed, touched or deleted.

There is no list of "already copied" files. A file is new when the folder has no
copy of it, and changed when the bytes differ, so a second connection finds nothing to do.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from . import fit, track
from .config import Config
from .i18n import t
from .track import Track

# A plain name only: it becomes a path here and a line in a notification.
# This also leaves out the "._name.fit" doubles macOS puts on FAT disks.
NAME = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}\.fit", re.IGNORECASE)


NEW, CHANGED = "new", "changed"


class CopyError(Exception):
    """The reason, in words for the owner."""


@dataclass
class Result:
    copied: dict[str, str] = field(default_factory=dict)  # recording → NEW or CHANGED
    problems: list[str] = field(default_factory=list)


def find_device(cfg: Config) -> Path | None:
    """GARMIN/Activities of the connected device. macOS mounts a second GARMIN as «GARMIN 1».

    A folder that is there but refuses us is returned too: pull() meets the same refusal and it gets reported.
    """
    for volume in sorted(cfg.volumes.glob("GARMIN*")):
        activities = volume / "GARMIN" / "Activities"
        try:
            os.stat(activities)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            pass
        return activities
    return None


def pull(cfg: Config, activities: Path, result: Result, before: Callable[[str, str, str], None] | None = None) -> None:
    """Fills `result` as it goes: when the cable comes out halfway, what was copied is still reported.

    `before(recording, kind, digest)` is called for a checked copy, just before it takes its place.
    A CopyError from it leaves things as they were, and the next run finds the recording new again.
    """
    cfg.originals.mkdir(parents=True, exist_ok=True)
    for name in sorted(os.listdir(activities)):
        if not NAME.fullmatch(name):
            continue
        stem = name[:-4]
        target, made_before = cfg.originals / f"{stem}.fit", cfg.tracks / f"{stem}.gpx"
        kind = CHANGED if target.exists() else NEW
        try:
            if copy(activities / name, target, made_before, before and partial(before, stem, kind)):
                result.copied[stem] = kind
        except CopyError as e:
            result.problems.append(str(e))
            continue
        if made_before.exists():
            continue
        try:
            convert(cfg, target)
        except fit.FitError:
            pass  # said once, when the copy is announced
        except OSError as e:
            result.problems.append(t("gpx_not_written", name=stem, why=e.strerror))


def copy(source: Path, target: Path, derived: Path, before: Callable[[str], None] | None = None) -> bool:
    """True when a new copy was made. The old copy is replaced only by a checked one.

    `derived`, the GPX of the old copy, goes first: a run that stops before the new GPX
    is written leaves none, and the next run makes it.
    """
    data = source.read_bytes()
    old = target.read_bytes() if target.exists() else None
    if old == data:
        return False
    if old is not None and _complete(old) and not _complete(data):
        raise CopyError(t("damaged_on_device", name=target.stem))
    modified = source.stat().st_mtime
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        with temporary.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        # the copy against the device once more: a file read differently twice is not a copy
        if temporary.read_bytes() != source.read_bytes():
            raise CopyError(t("copy_differs", name=target.stem))
        os.utime(temporary, (modified, modified))
        if before:
            before(digest(data))
        if old is not None:
            derived.unlink(missing_ok=True)
            _keep(target, old)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def convert(cfg: Config, original: Path) -> Track:
    """fit/NAME.fit → NAME.gpx. A recording without a single position gets no GPX."""
    made = track.build(original.stem, fit.read(original.read_bytes()))
    if made.points:
        target = cfg.tracks / f"{made.name}.gpx"
        temporary = target.with_name(f".{target.name}.tmp")
        try:
            temporary.write_text(track.gpx(made), encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return made


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _complete(data: bytes) -> bool:
    try:
        return fit.read(data).complete
    except fit.FitError:
        return False


def _keep(target: Path, old: bytes) -> None:
    """The version being replaced stays in fit/replaced/, named by its hash."""
    folder = target.parent / "replaced"
    folder.mkdir(exist_ok=True)
    os.replace(target, folder / f"{target.stem}-{digest(old)[:8]}.fit")
