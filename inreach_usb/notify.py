"""What the owner sees: the text of the notification, sending it, and opening the folder."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .track import Track

TITLE = "inReach"
SHOWN = 3  # more tracks than this are summed up in one line
# the text goes as an argument, never into the script
SCRIPT = "on run argv\ndisplay notification (item 1 of argv) with title (item 2 of argv)\nend run"
NO_ACCESS = (
    "Нет доступа к диску прибора. Системные настройки → Конфиденциальность и безопасность → "
    "Файлы и папки → разрешить «Съёмные тома»"
)


def km(metres: float) -> str:
    return f"{metres / 1000:.1f}".replace(".", ",") + " км"


def summary(new: list[Track], changed: list[Track], problems: list[str]) -> tuple[str, str]:
    """(title, text). Order: what arrived, then the sparse ones, then what went wrong."""
    parts = []
    if new:
        parts.append(f"новых треков — {len(new)}")
    if changed:
        parts.append(f"обновлено — {len(changed)}")
    if not parts:
        parts.append("забрать не удалось" if problems else "новых треков нет")
    return f"{TITLE}: {', '.join(parts)}", "\n".join(_lines(new + changed, problems))


def _lines(tracks: list[Track], problems: list[str]) -> list[str]:
    tracks = sorted(tracks, key=lambda t: t.started)
    if len(tracks) > SHOWN:
        first, last = (f"{t.started:%d.%m.%Y}" for t in (tracks[0], tracks[-1]))
        lines = [f"{first} – {last}, всего {km(sum(t.metres for t in tracks))}"]
    else:
        lines = [f"{t.started:%d.%m.%Y %H:%M} — {km(t.metres) if t.points else 'без координат'}" for t in tracks]
    sparse = [t for t in tracks if t.sparse]
    if len(sparse) == 1:
        share = round(sparse[0].sparse_share * 100)
        lines.append(f"⚠️ Редкий трек: {share}% пути — прямые линии между точками")
    elif sparse:
        lines.append(f"⚠️ Редкие треки: {', '.join(f'{t.started:%d.%m}' for t in sparse[:5])}" + "…" * (len(sparse) > 5))
    if problems:
        rest = f" (и ещё {len(problems) - 1})" if len(problems) > 1 else ""
        lines.append(f"⚠️ {problems[0]}{rest}")
    return lines or ["Всё уже в ~/inReach-tracks"]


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
