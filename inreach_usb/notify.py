"""What the owner sees: the text of the notification, sending it, and opening the folder."""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from .i18n import current, t
from .track import Track

TITLE = "inReach"
SHOWN = 3  # more tracks than this are summed up in one line
# the text goes as an argument, never into the script
SCRIPT = "on run argv\ndisplay notification (item 1 of argv) with title (item 2 of argv)\nend run"


def km(metres: float) -> str:
    number = f"{metres / 1000:.1f}"
    return t("km", km=number.replace(".", ",") if current() == "ru" else number)


def day(when: datetime, year: bool = True) -> str:
    if current() == "ru":
        return f"{when:%d.%m.%Y}" if year else f"{when:%d.%m}"
    return f"{when:%Y-%m-%d}" if year else f"{when:%m-%d}"


def summary(new: list[Track], changed: list[Track], problems: list[str]) -> tuple[str, str]:
    """(title, text). Order: what arrived, then the sparse ones, then what went wrong."""
    parts = []
    if new:
        parts.append(t("title_new", n=len(new)))
    if changed:
        parts.append(t("title_changed", n=len(changed)))
    if not parts:
        parts.append(t("title_failed" if problems else "title_nothing"))
    return f"{TITLE}: {', '.join(parts)}", "\n".join(_lines(new + changed, problems))


def caption(track: Track, updated: bool) -> str:
    """What is written under the file in Telegram. The times are of the first and the last point."""
    first, last = (datetime.fromtimestamp(p.time) for p in (track.segments[0][0], track.segments[-1][-1]))
    if first.date() == last.date():
        when = f"{day(first)}, {first:%H:%M}–{last:%H:%M}"
    else:
        when = f"{day(first)}, {first:%H:%M} – {day(last)}, {last:%H:%M}"
    lines = [f"🥾 {t('sent_track', when=when)} · {km(track.metres)}"]
    if updated:
        lines.append(t("sent_updated"))
    if track.sparse:
        lines.append(t("sparse_one", share=round(track.sparse_share * 100)))
    if not track.complete:
        lines.append(f"⚠️ {t('cut_short')}")
    return "\n".join(lines)


def _lines(tracks: list[Track], problems: list[str]) -> list[str]:
    tracks = sorted(tracks, key=lambda x: x.started)
    if len(tracks) > SHOWN:
        first, last = day(tracks[0].started), day(tracks[-1].started)
        lines = [t("span", first=first, last=last, km=km(sum(x.metres for x in tracks)))]
    else:
        lines = [
            f"{day(x.started)} {x.started:%H:%M} — {km(x.metres) if x.points else t('no_position')}" for x in tracks
        ]
    sparse = [x for x in tracks if x.sparse]
    if len(sparse) == 1:
        lines.append(t("sparse_one", share=round(sparse[0].sparse_share * 100)))
    elif sparse:
        days = ", ".join(day(x.started, year=False) for x in sparse[:5])
        lines.append(t("sparse_many", days=days) + "…" * (len(sparse) > 5))
    if problems:
        rest = t("more", n=len(problems) - 1) if len(problems) > 1 else ""
        lines.append(f"⚠️ {problems[0]}{rest}")
    return lines or [t("all_there")]


def reveal(path: Path) -> bool:
    """Opens the folder in Finder with this file selected: seen under Do Not Disturb too, where a banner is not."""
    command = ["/usr/bin/open", "-R", str(path)] if path.exists() else ["/usr/bin/open", str(path.parent)]
    return _run(command)


def send(title: str, text: str) -> bool:
    return _run(["/usr/bin/osascript", "-e", SCRIPT, text, title])


def _run(command: list[str]) -> bool:
    try:
        done = subprocess.run(command, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
