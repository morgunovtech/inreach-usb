"""Reading a FIT activity: the few messages a track needs, nothing else.

Format: Garmin's FIT protocol. A file is a header, records (definition or data)
and a CRC. Only `record` (the points) and `session` (the device's own distance)
are used. A file that breaks off is read as far as it goes and marked `complete = False`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .i18n import t

EPOCH = 631065600  # FIT counts seconds from 1989-12-31 UTC
RECORD, SESSION = 20, 18
TIMESTAMP = 253
# FIT base type → struct code, size, "no value"
TYPES = {
    0: ("B", 1, 0xFF),
    1: ("b", 1, 0x7F),
    2: ("B", 1, 0xFF),
    3: ("h", 2, 0x7FFF),
    4: ("H", 2, 0xFFFF),
    5: ("i", 4, 0x7FFFFFFF),
    6: ("I", 4, 0xFFFFFFFF),
    10: ("B", 1, 0),
    11: ("H", 2, 0),
    12: ("I", 4, 0),
    13: ("B", 1, 0xFF),
    14: ("q", 8, 0x7FFFFFFFFFFFFFFF),
    15: ("Q", 8, 0xFFFFFFFFFFFFFFFF),
    16: ("Q", 8, 0),
}
_CRC = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)  # fmt: skip


class FitError(ValueError):
    """Not a FIT file at all."""


@dataclass(frozen=True)
class Point:
    lat: float
    lon: float
    ele: float | None
    time: int  # Unix time


@dataclass
class Activity:
    points: list[Point] = field(default_factory=list)
    distance: float | None = None  # metres, as the device counted them
    complete: bool = True  # the CRC matches and nothing is cut off


def crc16(data: bytes) -> int:
    c = 0
    for x in data:
        for nibble in (x & 15, x >> 4):
            c = (c >> 4) ^ _CRC[c & 15] ^ _CRC[nibble]
    return c


def read(data: bytes) -> Activity:
    if len(data) < 12 or data[8:12] != b".FIT" or data[0] < 12:
        raise FitError(t("not_fit"))
    start, size = data[0], struct.unpack("<I", data[4:8])[0]
    end = start + size
    # size 0: the device has not closed the recording yet
    complete = size > 0 and len(data) >= end + 2 and crc16(data[: end + 2]) == 0
    body = data[start:end] if size else data[start:]
    out = Activity(complete=complete)
    metres = []
    for number, values in _messages(body, out):
        if number == RECORD:
            point = _point(values)
            if point:
                out.points.append(point)
        elif number == SESSION and 9 in values:
            metres.append(values[9] / 100)
    if metres:
        out.distance = sum(metres)
    return out


def _point(v: dict) -> Point | None:
    if not all(isinstance(v.get(k), int) for k in (0, 1, TIMESTAMP)):
        return None
    lat, lon = v[0] * 180 / 2**31, v[1] * 180 / 2**31
    if abs(lat) > 90:
        return None
    raw = v.get(78, v.get(2))  # enhanced altitude, then the plain one
    ele = raw / 5 - 500 if isinstance(raw, int) else None
    return Point(lat, lon, ele, v[TIMESTAMP] + EPOCH)


def _messages(b: bytes, out: Activity):
    """(global message number, {field: value}) one by one; stops where the data breaks off."""
    definitions: dict[int, tuple] = {}
    last = i = 0
    try:
        while i < len(b):
            head = b[i]
            i += 1
            stamp = None
            if head & 0x80:  # compressed timestamp: 5 bits on top of the last full one
                local = (head >> 5) & 3
                last += ((head & 31) - (last & 31)) & 31
                stamp = last
            elif head & 0x40:
                i = _definition(b, i, head, definitions)
                continue
            else:
                local = head & 15
            number, endian, fields, extra = definitions[local]
            values = {}
            if i + sum(size for _, size, _ in fields) + extra > len(b):
                raise IndexError
            for num, size, base in fields:
                value = _value(b[i : i + size], endian, base)
                i += size
                if value is not None:
                    values[num] = value
            i += extra
            if isinstance(values.get(TIMESTAMP), int):
                last = values[TIMESTAMP]
            elif stamp is not None:
                values[TIMESTAMP] = stamp
            yield number, values
    except (IndexError, KeyError, struct.error):
        out.complete = False


def _definition(b: bytes, i: int, head: int, definitions: dict) -> int:
    endian = ">" if b[i + 1] else "<"
    number = struct.unpack(endian + "H", b[i + 2 : i + 4])[0]
    count = b[i + 4]
    i += 5
    fields = [(b[i + 3 * j], b[i + 3 * j + 1], b[i + 3 * j + 2]) for j in range(count)]
    i += 3 * count
    extra = 0
    if head & 0x20:  # developer fields: only their size matters, to step over them
        count = b[i]
        i += 1
        extra = sum(b[i + 3 * j + 1] for j in range(count))
        i += 3 * count
    definitions[head & 15] = (number, endian, fields, extra)
    return i


def _value(raw: bytes, endian: str, base: int):
    """One number, or None: no value, an array, text or a float (a track needs none of these)."""
    code, width, invalid = TYPES.get(base & 31, (None, 0, None))
    if code is None or len(raw) != width:
        return None
    value = struct.unpack(endian + code, raw)[0]
    return None if value == invalid else value
