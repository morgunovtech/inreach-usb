"""An activity as a track: pieces between long pauses, kilometres, how dense it is, GPX."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from .fit import Activity, Point

# The device writes a point at least every 10 minutes, with rare gaps of up to half an hour.
# Anything longer is a pause: the two ends must not be joined by a line.
PAUSE = 30 * 60
# A track is sparse when much of the way lies between points more than a minute apart:
# on the map these are straight lines, not the road.
SPARSE_GAP = 60
SPARSE_SHARE = 0.25
SPARSE_MIN_METRES = 1000  # standing still gives rare points too, and that is fine


@dataclass(frozen=True)
class Track:
    name: str
    segments: list[list[Point]]
    metres: float
    sparse_share: float  # 0…1, the share of the way drawn by straight lines
    complete: bool

    @property
    def points(self) -> int:
        return sum(len(s) for s in self.segments)

    @property
    def sparse(self) -> bool:
        return self.sparse_share >= SPARSE_SHARE

    @property
    def started(self) -> datetime:
        """The device names a file by the local time of its start; the first fix otherwise."""
        try:
            return datetime.strptime(self.name, "%Y-%m-%d-%H-%M-%S")
        except ValueError:
            if not self.segments:
                return datetime.fromtimestamp(0)
            return datetime.fromtimestamp(self.segments[0][0].time)


def build(name: str, activity: Activity) -> Track:
    segments = split(activity.points)
    steps = [(b.time - a.time, distance(a, b)) for s in segments for a, b in zip(s, s[1:], strict=False)]
    walked = sum(m for _, m in steps)
    rare = sum(m for seconds, m in steps if seconds > SPARSE_GAP)
    return Track(
        name=name,
        segments=segments,
        metres=activity.distance if activity.distance is not None else walked,
        sparse_share=rare / walked if walked >= SPARSE_MIN_METRES else 0.0,
        complete=activity.complete,
    )


def split(points: list[Point]) -> list[list[Point]]:
    out: list[list[Point]] = []
    for p in points:
        if not out or p.time - out[-1][-1].time > PAUSE:
            out.append([])
        out[-1].append(p)
    return out


def distance(a: Point, b: Point) -> float:
    """Metres over the sphere (haversine)."""
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b.lon - a.lon) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(x)))


def gpx(track: Track) -> str:
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="inreach-usb" xmlns="http://www.topografix.com/GPX/1/1">',
        f"<trk><name>{escape(track.name)}</name>",
    ]
    for segment in track.segments:
        out.append("<trkseg>")
        for p in segment:
            ele = "" if p.ele is None else f"<ele>{p.ele:.1f}</ele>"
            when = datetime.fromtimestamp(p.time, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            out.append(f'<trkpt lat="{p.lat:.6f}" lon="{p.lon:.6f}">{ele}<time>{when}</time></trkpt>')
        out.append("</trkseg>")
    out += ["</trk>", "</gpx>", ""]
    return "\n".join(out)
