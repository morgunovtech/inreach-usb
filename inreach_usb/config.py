"""Where everything is. The settings are the language (i18n.py) and the chat for the tracks (telegram.py).

The tests pass their own folders.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Config:
    home: Path = field(default_factory=Path.home)
    volumes: Path = Path("/Volumes")

    @property
    def tracks(self) -> Path:
        return self.home / "inReach-tracks"

    @property
    def originals(self) -> Path:
        return self.tracks / "fit"

    @property
    def state_dir(self) -> Path:
        return self.home / "Library/Application Support/inreach-usb"

    @property
    def lang_file(self) -> Path:
        return self.state_dir / "lang"

    @property
    def telegram_file(self) -> Path:
        return self.state_dir / "telegram"

    @property
    def log(self) -> Path:
        return self.home / "Library/Logs/inreach-usb.log"
