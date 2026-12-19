import struct
import unittest
import xml.etree.ElementTree as ET

from inreach_usb import fit, track
from tests.helpers import START, activity, definition, semicircles, wrap

NS = {"g": "http://www.topografix.com/GPX/1/1"}


class Fit(unittest.TestCase):
    def test_points_altitude_and_distance(self):
        for endian in "<>":
            with self.subTest(endian=endian):
                got = fit.read(activity([0, 5], metres=111, endian=endian))
                self.assertTrue(got.complete)
                self.assertEqual([p.time for p in got.points], [START, START + 5])
                self.assertAlmostEqual(got.points[1].lat, -39.999, places=6)
                self.assertAlmostEqual(got.points[1].lon, -120, places=6)
                self.assertEqual(got.points[0].ele, 100)
                self.assertEqual(got.distance, 111)

    def test_crc_of_the_protocol(self):
        # CRC-16/ARC, the published check value
        self.assertEqual(fit.crc16(b"123456789"), 0xBB3D)

    def test_damaged_byte_is_noticed(self):
        data = bytearray(activity([0, 5, 10]))
        data[-3] ^= 1
        self.assertFalse(fit.read(bytes(data)).complete)

    def test_cut_file_gives_the_points_it_has(self):
        got = fit.read(activity([0, 5, 10])[:-8])
        self.assertFalse(got.complete)
        self.assertEqual(len(got.points), 2)

    def test_recording_not_closed_yet(self):
        data = bytearray(activity([0, 5])[:-2])
        data[4:8] = bytes(4)
        got = fit.read(bytes(data))
        self.assertFalse(got.complete)
        self.assertEqual(len(got.points), 2)

    def test_not_fit(self):
        for data in (b"", b"GIF89a", bytes(40)):
            with self.assertRaises(fit.FitError):
                fit.read(data)

    def test_point_without_position_is_skipped(self):
        body = definition(0, 20, [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)])
        body += b"\x00" + struct.pack("<Iii", 1_000_000_000, 0x7FFFFFFF, 0x7FFFFFFF)
        self.assertEqual(fit.read(wrap(body)).points, [])

    def test_compressed_timestamp_and_developer_fields(self):
        full = definition(0, 20, [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)])
        full += b"\x00" + struct.pack("<Iii", 1_000_000_000, 0, 0)
        # the same message with a compressed header and a 3-byte developer field to step over
        short = bytearray(definition(1, 20, [(0, 4, 0x85), (1, 4, 0x85)]))
        short[0] |= 0x20
        short += b"\x01\x00\x03\x00"
        offset = (1_000_000_000 + 7) & 31
        record = bytes([0x80 | 1 << 5 | offset]) + struct.pack("<ii", semicircles(1), 0) + b"abc"
        got = fit.read(wrap(full + bytes(short) + record + record))
        self.assertTrue(got.complete)
        self.assertEqual([p.time - fit.EPOCH for p in got.points], [1_000_000_000, 1_000_000_007, 1_000_000_007])


class Track(unittest.TestCase):
    def build(self, times, **kw):
        return track.build("2023-11-14-22-13-20", fit.read(activity(times, **kw)))

    def test_long_pause_splits_the_track(self):
        day = 86400
        made = self.build([0, 600, 2400, 2400 + track.PAUSE + 1, 14 * day])
        self.assertEqual([len(s) for s in made.segments], [3, 1, 1])

    def test_gpx_is_valid_and_complete(self):
        made = self.build([0, 5, 86400])
        root = ET.fromstring(track.gpx(made))
        self.assertEqual(len(root.findall("g:trk", NS)), 1)
        self.assertEqual([len(s) for s in root.findall("g:trk/g:trkseg", NS)], [2, 1])
        point = root.find("g:trk/g:trkseg/g:trkpt", NS)
        self.assertEqual((point.get("lat"), point.get("lon")), ("-40.000000", "-120.000000"))
        self.assertEqual(point.find("g:ele", NS).text, "100.0")
        self.assertEqual(point.find("g:time", NS).text, "2023-11-14T22:13:20Z")

    def test_distance_from_the_device_first(self):
        self.assertEqual(self.build([0, 5], metres=500).metres, 500)
        self.assertAlmostEqual(self.build([0, 5]).metres, 111.2, places=1)

    def test_sparse(self):
        self.assertFalse(self.build(range(0, 100, 5)).sparse)
        rare = self.build(range(0, 12000, 600))
        self.assertTrue(rare.sparse)
        self.assertAlmostEqual(rare.sparse_share, 1)
        # standing still gives rare points too
        self.assertFalse(self.build(range(0, 12000, 600), step=0.00001).sparse)

    def test_pause_does_not_make_a_track_sparse(self):
        self.assertFalse(self.build([*range(0, 100, 5), *range(90000, 90100, 5)]).sparse)
