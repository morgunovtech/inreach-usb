"""Where everything is. No settings file: the tests pass their own folders."""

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
    def log(self) -> Path:
        return self.home / "Library/Logs/inreach-usb.log"
