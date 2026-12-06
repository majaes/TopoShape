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
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toposhape import gebco_download as gebco  # noqa: E402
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

    do_HEAD = do_GET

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

    def test_oversized_archive_is_refused_without_filling_the_disk(self):
        big = gzip.compress(b"\0" * (3601 * 3601 * 2 + 5 * 1024 * 1024))
        with self.assertRaises(dl.DownloadError) as ctx:
            dl.extract_hgt(self._write("big.gz", big), "N45E006", self.tmp.name)
        self.assertIn("larger than a tile", str(ctx.exception))
        self.assertFalse([n for n in os.listdir(self.tmp.name) if n.endswith((".part", ".hgt"))])

    def test_existing_tiles_are_skipped(self):
        existing = self._write("N45E006.hgt", HGT)
        self.assertEqual(dl.download_tile("N45E006", self.tmp.name), existing)
        self.assertEqual(Handler.seen, [])

    def test_probe_tells_whether_a_source_answers(self):
        self.assertEqual(dl.probe(self.url + "/gz/file"), (True, ""))
        self.assertEqual(dl.probe(self.url + "/html"), (True, ""))
        ok, reason = dl.probe(self.url + "/missing")
        self.assertIs(ok, False)
        self.assertIn("404", reason)

    def test_probe_a_server_refusing_head_is_still_alive(self):
        import io
        import urllib.error

        class Refuses:
            def __init__(self, code):
                self.code = code

            def open(self, request, timeout=None):
                raise urllib.error.HTTPError(request.full_url, self.code, "x", {}, io.BytesIO())

        for code in (403, 405, 501):
            self.assertEqual(dl.probe("http://x/y", opener=Refuses(code)), (True, ""), code)
        for code in (404, 500, 503):
            self.assertIs(dl.probe("http://x/y", opener=Refuses(code))[0], False, code)

    def test_probe_head_error_is_confirmed_by_a_ranged_get(self):
        import io
        import urllib.error

        class HeadBroken:
            """A server that answers 500 to HEAD but serves the file (seen on the GEBCO host)."""

            def __init__(self):
                self.methods = []

            def open(self, request, timeout=None):
                self.methods.append(request.get_method())
                if request.get_method() == "HEAD":
                    raise urllib.error.HTTPError(request.full_url, 500, "Internal Server Error", {}, io.BytesIO())
                return io.BytesIO(b"x")

        opener = HeadBroken()
        self.assertEqual(dl.probe("http://x/y", opener=opener), (True, ""))
        self.assertEqual(opener.methods, ["HEAD", "GET"])

    def test_probe_connection_refused_is_unavailable(self):
        import socket

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        ok, reason = dl.probe("http://127.0.0.1:%d/x" % port, opener=urllib.request.build_opener(
            urllib.request.ProxyHandler({})))
        self.assertIs(ok, False)
        self.assertIn("Network error", reason)

    def test_probe_never_waits_longer_than_its_deadline(self):
        import time

        class Stalled:
            def open(self, request, timeout=None):
                time.sleep(3)
                raise OSError("late")

        started = time.time()
        ok, reason = dl.probe("http://example.invalid/x", opener=Stalled(), deadline=0.5)
        self.assertIsNone(ok)
        self.assertLess(time.time() - started, 2)
        self.assertIn("no answer", reason)

    def test_probe_slow_server_is_undecided_not_down(self):
        import socket

        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)               # accepts the connection (backlog) but never answers
        try:
            ok, _ = dl.probe("http://127.0.0.1:%d/x" % server.getsockname()[1], timeout=1, deadline=4,
                             opener=urllib.request.build_opener(urllib.request.ProxyHandler({})))
        finally:
            server.close()
        self.assertIsNone(ok)

    def test_url(self):
        self.assertEqual(dl.tile_url("S01W001"),
                         "https://elevation-tiles-prod.s3.amazonaws.com/skadi/S01/S01W001.hgt.gz")


class FakeBand:
    """Stands for the remote GEBCO band: value = 10 * (row from the south) + (column from -180°) mod 7, Int16."""

    def __init__(self):
        self.reads = []

    def ReadAsArray(self, x, y, w, h):
        import numpy as np

        self.reads.append((x, y, w, h))
        rows = (np.arange(y, y + h) % 3000).reshape(-1, 1)
        cols = (np.arange(x, x + w) % 7).reshape(1, -1)
        return (rows * 10 + cols).astype(np.int16)


class GebcoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def run_download(self, names, **kw):
        band = FakeBand()
        paths = gebco.download_tiles(names, self.tmp.name, tiles.parse_tile, opener=lambda: band, **kw)
        return paths, band

    def test_tiles_are_cut_with_the_right_georeferencing_and_orientation(self):
        from osgeo import gdal

        paths, _ = self.run_download(["N45E006"])
        ds = gdal.Open(paths[0])
        self.assertEqual((ds.RasterXSize, ds.RasterYSize), (240, 240))
        gt = ds.GetGeoTransform()
        self.assertAlmostEqual(gt[0], 6.0)
        self.assertAlmostEqual(gt[3], 46.0)                        # north edge
        self.assertAlmostEqual(gt[1], 1 / 240)
        self.assertAlmostEqual(gt[5], -1 / 240)
        data = ds.GetRasterBand(1).ReadAsArray()
        y0 = (45 + 90) * 240
        self.assertEqual(int(data[239, 0]), (y0 % 3000) * 10 + ((6 + 180) * 240) % 7)    # last row = south edge
        self.assertEqual(int(data[0, 0]), ((y0 + 239) % 3000) * 10 + ((6 + 180) * 240) % 7)   # first row = north
        self.assertIn("4326", ds.GetProjection())

    def test_gdal_uses_the_system_proxy(self):
        import urllib.request

        orig = urllib.request.getproxies, urllib.request.proxy_bypass
        urllib.request.getproxies = lambda: {"https": "http://10.0.0.1:8080"}
        urllib.request.proxy_bypass = lambda host: host == "localhost"
        try:
            self.assertEqual(gebco.proxy_for("https://data.source.coop/x.tif"), "http://10.0.0.1:8080")
            self.assertIsNone(gebco.proxy_for("https://localhost/x.tif"))
            self.assertIsNone(gebco.proxy_for("http://data.source.coop/x.tif"))
        finally:
            urllib.request.getproxies, urllib.request.proxy_bypass = orig

    def test_north_up_mirror_gives_the_same_tile_orientation(self):
        from osgeo import gdal

        class NorthUp(FakeBand):
            """Value = 10 * (row from the NORTH) + column mod 7: the cloud-optimized mirror layout."""
            north_up = True

            def ReadAsArray(self, x, y, w, h):
                import numpy as np

                self.reads.append((x, y, w, h))
                return ((np.arange(y, y + h) % 3000).reshape(-1, 1) * 10 + (np.arange(x, x + w) % 7)).astype(np.int16)
        band = NorthUp()
        paths = gebco.download_tiles(["N45E006"], self.tmp.name, tiles.parse_tile, opener=lambda: band)
        ds = gdal.Open(paths[0])
        data = ds.GetRasterBand(1).ReadAsArray()
        y0 = (90 - 45 - 1) * 240
        self.assertEqual(min(y for x, y, w, h in band.reads), y0)
        self.assertEqual(int(data[0, 0]), (y0 % 3000) * 10 + ((6 + 180) * 240) % 7)             # first row = north
        self.assertEqual(int(data[239, 0]), ((y0 + 239) % 3000) * 10 + ((6 + 180) * 240) % 7)

    def test_check_falls_back_to_ceda_when_the_mirror_is_down(self):
        from toposhape import srtm_download

        answers = {gebco.MIRROR_URL: (False, "down"), gebco.URL: (True, "")}
        orig = srtm_download.probe
        srtm_download.probe = lambda url, opener=None, **kw: answers[url]
        try:
            self.assertEqual(gebco.check(), (True, ""))
            answers[gebco.URL] = (False, "also down")
            self.assertEqual(gebco.check(), (False, "down"))
        finally:
            srtm_download.probe = orig

    def test_tiles_of_one_latitude_band_share_one_read(self):
        paths, band = self.run_download(["N45E006", "N45E007", "N46E006"])
        self.assertEqual(len(paths), 3)
        bands = {(x, w) for x, y, w, h in band.reads if y < (46 + 90) * 240}
        self.assertEqual(bands, {((6 + 180) * 240, 480)})          # one strip 2 tiles wide for the 45° band
        self.assertEqual(sum(h for x, y, w, h in band.reads), 480)

    def test_existing_tiles_are_skipped_and_progress_reported(self):
        paths, _ = self.run_download(["N45E006"])
        seen = []
        paths2, band = self.run_download(["N45E006"], progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(paths2, paths)
        self.assertEqual(band.reads, [])
        _, band = self.run_download(["N45E006"], skip_existing=False, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen[-1], (240, 240))

    def test_failed_write_leaves_no_partial_file(self):
        class Wrong(FakeBand):
            def ReadAsArray(self, x, y, w, h):
                import numpy as np

                return np.zeros((h, w), dtype=np.int16)
        os.mkdir(os.path.join(self.tmp.name, "locked"))
        with self.assertRaises(gebco.DownloadError):
            gebco.download_tiles(["N45E006"], os.path.join(self.tmp.name, "locked", "missing"), tiles.parse_tile,
                                 opener=Wrong)
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "locked")), [])

    def test_cancel_leaves_no_file(self):
        with self.assertRaises(gebco.Cancelled):
            self.run_download(["N45E006"], cancelled=lambda: True)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_read_error_is_explained(self):
        class Broken(FakeBand):
            def ReadAsArray(self, *a):
                raise RuntimeError("connection reset")

        with self.assertRaises(gebco.DownloadError) as ctx:
            gebco.download_tiles(["N45E006"], self.tmp.name, tiles.parse_tile, opener=Broken)
        self.assertIn("Network error", str(ctx.exception))
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_bad_name(self):
        with self.assertRaises(gebco.DownloadError):
            gebco.download_tiles(["hello"], self.tmp.name, tiles.parse_tile, opener=FakeBand)

    def test_source_texts_have_a_french_translation(self):
        from toposhape import download_tab, i18n

        for table in (download_tab.SOURCE_TITLES,):
            for key in download_tab.SOURCES:
                self.assertIn(table[key], i18n.FR, table[key][:40])

    def test_every_sea_tile_name_is_valid_for_gebco(self):
        self.assertEqual(tiles.parse_tile("S90E179"), (-90, 179))
        self.assertEqual(tiles.parse_tile("N89W180"), (89, -180))


if __name__ == "__main__":
    unittest.main()
