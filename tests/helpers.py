"""Synthetic FIT files. Every position here is made up: a straight line in the open ocean."""

from __future__ import annotations

import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from inreach_usb import telegram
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


class Keychain:
    """Stands in for /usr/bin/security: the tests never touch the real Keychain."""

    def __init__(self):
        self.token: str | None = None
        self.broken = False
        self.arguments: list[tuple[str, ...]] = []

    def __call__(self, *args: str, typed: str = "") -> subprocess.CompletedProcess:
        self.arguments.append(args)
        if self.broken:
            return subprocess.CompletedProcess(args, 36, "", "User interaction is not allowed.")
        if args[0] == "-i":
            self.token = typed.split()[-1]
        elif self.token is None:
            return subprocess.CompletedProcess(args, telegram.NOT_FOUND, "", "could not be found")
        elif args[0] == "delete-generic-password":
            self.token = None
        return subprocess.CompletedProcess(args, 0, f"{self.token}\n", "")


class DeviceCase(unittest.TestCase):
    """A home folder and a fake /Volumes, with a device that can be connected."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.cfg = Config(home=root / "home", volumes=root / "Volumes")
        self.cfg.home.mkdir()
        self.cfg.volumes.mkdir()
        self.keychain = Keychain()
        patch = mock.patch.object(telegram, "_security", self.keychain)
        patch.start()
        self.addCleanup(patch.stop)

    def connect(self, files: dict[str, bytes], volume: str = "GARMIN") -> Path:
        activities = self.cfg.volumes / volume / "GARMIN" / "Activities"
        activities.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (activities / name).write_bytes(data)
        return activities
