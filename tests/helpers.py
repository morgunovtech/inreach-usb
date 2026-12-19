"""Synthetic FIT files. Every position here is made up: a straight line in the open ocean."""

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from inreach_usb.config import Config
from inreach_usb.fit import EPOCH, crc16

START = 1_700_000_000  # Unix time of the first point
STEP = 0.001  # degrees of latitude between neighbouring points, about 111 m


def semicircles(degrees: float) -> int:
    return round(degrees * 2**31 / 180)


def definition(local: int, number: int, fields: list[tuple[int, int, int]], endian: str = "<") -> bytes:
    head = struct.pack("BBB", 0x40 | local, 0, endian == ">") + struct.pack(endian + "HB", number, len(fields))
    return head + b"".join(struct.pack("BBB", *f) for f in fields)


def wrap(body: bytes) -> bytes:
    head = struct.pack("<BBHI4s", 14, 0x20, 2100, len(body), b".FIT")
    data = head + struct.pack("<H", crc16(head)) + body
    return data + struct.pack("<H", crc16(data))


def activity(times: list[int], metres: float | None = None, step: float = STEP, endian: str = "<") -> bytes:
    """A recording with a point at every offset (seconds from START), moving north by `step` degrees."""
    body = definition(0, 20, [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (2, 2, 0x84)], endian)
    for i, t in enumerate(times):
        body += b"\x00" + struct.pack(
            endian + "IiiH", START + t - EPOCH, semicircles(-40 + i * step), semicircles(-120), (100 + 500) * 5
        )
    if metres is not None:
        body += definition(1, 18, [(253, 4, 0x86), (9, 4, 0x86)], endian)
        body += b"\x01" + struct.pack(endian + "II", START - EPOCH, round(metres * 100))
    return wrap(body)


class DeviceCase(unittest.TestCase):
    """A home folder and a fake /Volumes, with a device that can be connected."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.cfg = Config(home=root / "home", volumes=root / "Volumes")
        self.cfg.home.mkdir()
        self.cfg.volumes.mkdir()

    def connect(self, files: dict[str, bytes], volume: str = "GARMIN") -> Path:
        activities = self.cfg.volumes / volume / "GARMIN" / "Activities"
        activities.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (activities / name).write_bytes(data)
        return activities
