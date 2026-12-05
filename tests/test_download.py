# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""SRTM tile names, the tile index and the download engine (local HTTP servers only: nothing leaves the machine)."""

import gzip
import http.server
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toposhape import srtm_download as dl  # noqa: E402
from toposhape import srtm_tiles as tiles  # noqa: E402

HGT = b"\0" * (3601 * 3601 * 2)


class TileTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(tiles.tile_name(45.5, 6.2), "N45E006")
        self.assertEqual(tiles.tile_name(-0.1, -0.1), "S01W001")
        self.assertEqual(tiles.tile_name(0, 0), "N00E000")
        self.assertEqual(tiles.parse_tile("s56w071"), (-56, -71))
        self.assertIsNone(tiles.parse_tile("N95E006"))
        self.assertIsNone(tiles.parse_tile("hello"))
        self.assertEqual(tiles.tile_bounds("S01W001"), (-1, -1, 0, 0))

    def test_index_matches_nasa_listing(self):
        index = tiles.load_index()
        self.assertEqual(len(index), 14295)
        self.assertIn("N00E006", index)
        self.assertNotIn("N80E006", index)            # SRTM stops at 60°N
        self.assertTrue(all(tiles.parse_tile(n) for n in index))

    def test_tiles_in_bounds(self):
        names = tiles.tiles_in_bounds(5.5, 44.5, 7.5, 45.5, only_existing=False)
        self.assertEqual(names, ["N44E005", "N44E006", "N44E007", "N45E005", "N45E006", "N45E007"])
        self.assertEqual(tiles.tiles_in_bounds(0.1, 0.1, 0.9, 0.9, only_existing=False), ["N00E000"])
        self.assertEqual(tiles.tiles_in_bounds(-20, 80, -10, 85), [])      # nothing there
        self.assertEqual(tiles.tiles_in_bounds(10, 10, 5, 5, only_existing=False)[0], "N05E005")   # swapped corners

    def test_place_parsing(self):
        self.assertEqual(tiles.parse_place("45.5, 6.2"), (45.5, 6.2))
        self.assertEqual(tiles.parse_place("-12,5 30,25"), (-12.5, 30.25))
        self.assertEqual(tiles.parse_place("N45E006"), (45.5, 6.5))
        self.assertIsNone(tiles.parse_place("Paris"))
        self.assertIsNone(tiles.parse_place("95, 6"))


class Handler(http.server.BaseHTTPRequestHandler):
    seen = []
    gz_bytes = b""

    def log_message(self, *args):
        pass

    def do_GET(self):
        Handler.seen.append(self.path)
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/gz/file")
            self.end_headers()
        elif self.path.startswith("/gz"):
            self._send(Handler.gz_bytes, "application/x-gzip")
        elif self.path.startswith("/html"):
            self._send(b"<html>nope</html>", "text/html")
        elif self.path.startswith("/short"):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"x" * 10)
        else:
            self.send_response(404)
            self.end_headers()

    def _send(self, data, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Handler.gz_bytes = gzip.compress(HGT)
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        Handler.seen.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def dest(self, name):
        return os.path.join(self.tmp.name, name)

    def _write(self, name, data):
        path = self.dest(name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_fetch_follows_redirects_and_leaves_no_part_file(self):
        path = self.dest("t.gz")
        self.assertEqual(dl.fetch(self.url + "/redirect", path), len(Handler.gz_bytes))
        self.assertEqual(os.listdir(self.tmp.name), ["t.gz"])

    def test_extract(self):
        out = dl.extract_hgt(self._write("N45E006.hgt.gz", Handler.gz_bytes), "N45E006", self.tmp.name)
        self.assertTrue(out.endswith("N45E006.hgt") and os.path.getsize(out) == 3601 * 3601 * 2)

    def test_errors_are_explained_and_leave_no_file(self):
        for route, text in (("/missing", "not available"), ("/html", "web page"), ("/short", "Incomplete")):
            with self.subTest(route=route):
                with self.assertRaises(dl.DownloadError) as ctx:
                    dl.fetch(self.url + route, self.dest("x.bin"))
                self.assertIn(text, str(ctx.exception))
                self.assertEqual(os.listdir(self.tmp.name), [])

    def test_network_error_is_explained(self):
        with self.assertRaises(dl.DownloadError) as ctx:
            dl.fetch("http://127.0.0.1:1/x", self.dest("x.bin"), timeout=2)
        self.assertIn("Network error", str(ctx.exception))

    def test_cancel_removes_the_partial_file(self):
        with self.assertRaises(dl.Cancelled):
            dl.fetch(self.url + "/gz/x", self.dest("c.gz"), cancelled=lambda: True)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_progress_is_reported(self):
        seen = []
        dl.fetch(self.url + "/gz/x", self.dest("p.gz"), progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen[-1], (len(Handler.gz_bytes), len(Handler.gz_bytes)))

    def test_rejects_bad_archives(self):
        with self.assertRaises(dl.DownloadError):
            dl.extract_hgt(self._write("bad.gz", b"not gzip"), "N45E006", self.tmp.name)
        with self.assertRaises(dl.DownloadError):
            dl.extract_hgt(self._write("small.gz", gzip.compress(b"too small")), "N45E006", self.tmp.name)
        self.assertFalse([n for n in os.listdir(self.tmp.name) if n.endswith((".part", ".hgt"))])

    def test_existing_tiles_are_skipped(self):
        existing = self._write("N45E006.hgt", HGT)
        self.assertEqual(dl.download_tile("N45E006", self.tmp.name), existing)
        self.assertEqual(Handler.seen, [])

    def test_url(self):
        self.assertEqual(dl.tile_url("S01W001"),
                         "https://elevation-tiles-prod.s3.amazonaws.com/skadi/S01/S01W001.hgt.gz")


if __name__ == "__main__":
    unittest.main()
