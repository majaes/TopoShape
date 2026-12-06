# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the TopoShape engine (NumPy + GDAL, no user interface).

Run with the Python bundled with QGIS (see DEVELOPMENT.md):
    python-qgis.bat -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GDAL_EXCEPTIONS_BEFORE_IMPORT = gdal.GetUseExceptions()

from toposhape import core, detect  # noqa: E402


def make_dem(path, w=220, h=180, dtype=gdal.GDT_Int16, epsg=32633, pixel=90.0, void=True, geotransform=None):
    """Synthetic DEM: Gaussian hills + (optionally) a no-data area."""
    yy, xx = np.mgrid[0:h, 0:w]
    z = 300 + 400 * np.exp(-((xx - 70) ** 2 + (yy - 60) ** 2) / 900.0) \
        + 250 * np.exp(-((xx - 150) ** 2 + (yy - 110) ** 2) / 500.0)
    z += 8 * np.sin(xx / 6.0) * np.cos(yy / 5.0)
    arr = z.astype(np.int16 if dtype == gdal.GDT_Int16 else np.float32)
    if void:
        arr[:20, :30] = 32767
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, dtype)
    ds.SetGeoTransform(geotransform or (500000.0, pixel, 0.0, 1000000.0, 0.0, -pixel))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    if void:
        band.SetNoDataValue(32767)
    band.WriteArray(arr)
    ds.FlushCache()
    ds = None
    return path


class CancelAfter:
    """Minimal feedback object: reports 'cancelled' after n checks."""

    def __init__(self, n):
        self.n, self.calls, self.progress = n, 0, []

    def isCanceled(self):  # noqa: N802
        self.calls += 1
        return self.calls > self.n

    def setProgress(self, value):  # noqa: N802
        self.progress.append(value)


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dem = make_dem(os.path.join(self.tmp.name, "dem.tif"))

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name):
        ds = gdal.Open(os.path.join(self.tmp.name, name))
        arr = ds.ReadAsArray()
        n = ds.RasterCount
        ds = None
        return arr, n

    # ------------------------------------------------------------ detection
    def test_detect_srtm(self):
        self.assertTrue(detect.check_srtm(self.dem)[0])
        bad = os.path.join(self.tmp.name, "rgb.tif")
        ds = gdal.GetDriverByName("GTiff").Create(bad, 50, 50, 3, gdal.GDT_Byte)
        ds.SetGeoTransform((0, 90, 0, 0, 0, -90))
        ds = None
        ok, why = detect.check_srtm(bad)
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_sea_floor_depths_are_valid_but_voids_are_not(self):
        arr = np.array([[-8000.0, -600.0, 0.0, 4000.0, -32768.0, 12000.0]], np.float32)
        self.assertEqual(core._valid_mask(arr, None).tolist(), [[True, True, True, True, False, False]])
        path = os.path.join(tempfile.mkdtemp(), "bathy.tif")
        ds = gdal.GetDriverByName("GTiff").Create(path, 20, 20, 1, gdal.GDT_Int16)
        ds.SetGeoTransform((0, 0.004, 0, 1, 0, -0.004))
        ds.GetRasterBand(1).WriteArray(np.linspace(-3000, 500, 400).reshape(20, 20).astype(np.int16))
        ds = None
        zmin, zmax = core.source_zrange(path)
        self.assertLess(zmin, -2800)             # the depths below -500 m are part of the palette range

    def test_detect_accepts_gebco_grids_but_not_coarse_ones(self):
        def make(name, pixel, low):
            path = os.path.join(self.tmp.name, name)
            ds = gdal.GetDriverByName("GTiff").Create(path, 60, 60, 1, gdal.GDT_Int16)
            ds.SetGeoTransform((6.0, pixel, 0, 46.0, 0, -pixel))
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(4326)
            ds.SetProjection(srs.ExportToWkt())
            ds.GetRasterBand(1).WriteArray(np.linspace(low, low + 3000, 3600).reshape(60, 60).astype("int16"))
            ds = None
            return path

        self.assertTrue(detect.check_srtm(make("gebco.tif", 1 / 240, -4000))[0])          # 15 arc-seconds, deep sea
        self.assertFalse(detect.check_srtm(make("coarse.tif", 0.05, 0))[0])               # 3 arc-minutes
        self.assertFalse(detect.check_srtm(make("abyss.tif", 1 / 240, -20000))[0])        # impossible depths

    def test_detect_junk_and_missing_files(self):
        junk = os.path.join(self.tmp.name, "junk.tif")
        open(junk, "wb").write(b"not a tiff")
        self.assertEqual(detect.check_srtm(junk), (False, "unreadable format"))
        self.assertEqual(detect.check_srtm(os.path.join(self.tmp.name, "nope.tif")), (False, "file not found"))

    def test_detect_rejects_rotated_raster(self):
        rot = make_dem(os.path.join(self.tmp.name, "rot.tif"),
                       geotransform=(500000.0, 90.0, 5.0, 1000000.0, 5.0, -90.0))
        ok, why = detect.check_srtm(rot)
        self.assertFalse(ok)
        self.assertIn("rotated", why)
        with self.assertRaises(core.RasterError):
            core.run(rot, os.path.join(self.tmp.name, "out.tif"), core.params_for_detail(0.5))

    def test_detect_cache(self):
        calls = []
        original = detect._check_uncached
        detect._check_uncached = lambda path: calls.append(path) or original(path)
        try:
            detect._CACHE.clear()
            self.assertTrue(detect.check_srtm(self.dem)[0])
            self.assertTrue(detect.check_srtm(self.dem)[0])
            self.assertEqual(len(calls), 1, "the second call must come from the cache")
            os.utime(self.dem, (1, 1))            # modification time changes -> the file is checked again
            detect.check_srtm(self.dem)
            self.assertEqual(len(calls), 2)
        finally:
            detect._check_uncached = original
            detect._CACHE.clear()

    # ----------------------------------------------------------------- engine
    def test_gray_output(self):
        out = os.path.join(self.tmp.name, "gray.tif")
        self.assertTrue(core.run(self.dem, out, core.params_for_detail(0.5)))
        arr, n = self.read("gray.tif")
        self.assertEqual(n, 1)
        self.assertEqual(arr.dtype, np.uint8)
        self.assertTrue((arr[:20, :30] == 0).all(), "the no-data area must stay at 0")
        valid = arr[30:, 40:]
        self.assertGreaterEqual(int(valid.min()), 1)
        self.assertGreater(int(valid.max()) - int(valid.min()), 30, "the relief must be contrasted")

    def test_color_output_rgba(self):
        out = os.path.join(self.tmp.name, "color.tif")
        p = core.params_for_detail(0.5)
        p.mode, p.color_mix = "couleur", 1.0
        p.palette_stops = [(300.0, (0.2, 0.5, 0.2)), (500.0, (0.8, 0.7, 0.4)), (800.0, (1.0, 1.0, 1.0))]
        self.assertTrue(core.run(self.dem, out, p))
        arr, n = self.read("color.tif")
        self.assertEqual(n, 4)
        self.assertTrue((arr[3, :20, :30] == 0).all(), "alpha = 0 on the no-data area")
        self.assertTrue((arr[3, 40:, 40:] == 255).all())

    def test_window_matches_full_run(self):
        full = os.path.join(self.tmp.name, "full.tif")
        win = os.path.join(self.tmp.name, "win.tif")
        p = core.params_for_detail(0.5)
        core.run(self.dem, full, p)
        self.assertTrue(core.render_window(self.dem, win, p, (60, 50, 100, 80)))
        a, _ = self.read("full.tif")
        b, _ = self.read("win.tif")
        ref = a[50:130, 60:160].astype(int)
        self.assertEqual(b.shape, ref.shape)
        self.assertLess(float(np.abs(b.astype(int) - ref).mean()), 3.0)

    def test_detail_interpolation(self):
        lo, mid, hi = core.params_for_detail(0), core.params_for_detail(0.5), core.params_for_detail(1)
        self.assertEqual(lo.detail_radius, core.LEVELS["faible"]["detail_radius"])
        self.assertEqual(hi.detail_radius, core.LEVELS["moyen"]["detail_radius"])
        self.assertAlmostEqual(mid.detail_radius, (lo.detail_radius + hi.detail_radius) / 2)

    def test_image_adjustments(self):
        p = core.ReliefParams()
        a = np.linspace(0, 1, 50, dtype=np.float32).reshape(5, 10)
        self.assertTrue(np.array_equal(core.adjust_image(a, p), a))
        p.invert = True
        self.assertTrue(np.allclose(core.adjust_image(a, p), 1 - a))
        p = core.ReliefParams()
        p.gamma = 2.0
        self.assertTrue((core.adjust_image(a, p) >= a - 1e-6).all(), "gamma > 1 brightens")
        rgb = np.dstack([a, a * 0.5, a * 0.2])
        p = core.ReliefParams()
        p.saturation = -100
        out = core.adjust_image(rgb, p)
        self.assertTrue(np.allclose(out[..., 0], out[..., 1], atol=1e-5), "saturation -100: gray")

    def test_palette_stops_colorize(self):
        p = core.ReliefParams()
        p.palette_stops = [(0.0, (0.0, 0.0, 0.0)), (1000.0, (1.0, 1.0, 1.0))]
        p.hypso, p.tint, p.relief_gain = 1.0, 0.0, 0.0
        g = np.full((4, 4), 0.5, np.float32)
        z = np.array([[0, 250, 500, 1000]] * 4, np.float32)
        rgb = core.colorize(g, z, p, 0.0, 1.0)
        self.assertLess(rgb[0, 0, 0], rgb[0, 3, 0], "higher = lighter")

    def test_geographic_dem(self):
        geo = os.path.join(self.tmp.name, "geo.tif")
        make_dem(geo, epsg=4326, pixel=0.0008333)
        out = os.path.join(self.tmp.name, "geo_out.tif")
        self.assertTrue(core.run(geo, out, core.params_for_detail(0.3)))
        arr, _ = self.read("geo_out.tif")
        self.assertGreater(int(arr[40:, 40:].max()), int(arr[40:, 40:].min()))

    def test_edge_case_rasters(self):
        """Tiny, 1-pixel-wide, constant and all-no-data rasters must not crash and must give finite output."""
        rng = np.random.default_rng(1)
        cases = {"3x3": rng.integers(100, 300, (3, 3)), "1x50": rng.integers(100, 300, (1, 50)),
                 "50x1": rng.integers(100, 300, (50, 1)), "constant": np.full((60, 60), 250),
                 "all_nodata": np.full((60, 60), 32767)}
        for name, arr in cases.items():
            src = os.path.join(self.tmp.name, name + ".tif")
            h, w = arr.shape
            ds = gdal.GetDriverByName("GTiff").Create(src, w, h, 1, gdal.GDT_Int16)
            ds.SetGeoTransform((500000.0, 90.0, 0, 1000000.0, 0, -90.0))
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(32633)
            ds.SetProjection(srs.ExportToWkt())
            ds.GetRasterBand(1).SetNoDataValue(32767)
            ds.GetRasterBand(1).WriteArray(arr.astype(np.int16))
            ds = None
            for mode in ("gris", "couleur"):
                p = core.params_for_detail(0.4)
                p.mode, p.color_mix = mode, 1.0 if mode == "couleur" else 0.0
                p.palette_stops = [(0.0, (0, .5, 0)), (3000.0, (1, 1, 1))] if mode == "couleur" else None
                out = os.path.join(self.tmp.name, "%s_%s.tif" % (name, mode))
                with self.subTest(case=name, mode=mode):
                    self.assertTrue(core.run(src, out, p))
                    self.assertTrue(np.isfinite(gdal.Open(out).ReadAsArray().astype(float)).all())

    # ------------------------------------------- GDAL state and failure handling
    def test_gdal_exception_mode_is_never_changed(self):
        """GDAL exception mode is process-wide: the plugin must leave it exactly as it found it."""
        self.assertEqual(gdal.GetUseExceptions(), GDAL_EXCEPTIONS_BEFORE_IMPORT, "changed by importing the plugin")
        before = gdal.GetUseExceptions()
        core.run(self.dem, os.path.join(self.tmp.name, "x.tif"), core.params_for_detail(0.5))
        detect.check_srtm(self.dem)
        self.assertEqual(gdal.GetUseExceptions(), before)

    def test_unreadable_source_raises_raster_error(self):
        junk = os.path.join(self.tmp.name, "junk.tif")
        open(junk, "wb").write(b"not a tiff")
        with self.assertRaises(core.RasterError):
            core.run(junk, os.path.join(self.tmp.name, "out.tif"), core.params_for_detail(0.5))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "out.tif")))

    def test_uncreatable_output_raises_raster_error(self):
        with self.assertRaises(core.RasterError):
            core.run(self.dem, os.path.join(self.tmp.name, "no_such_dir", "out.tif"), core.params_for_detail(0.5))

    def test_cancel_removes_the_partial_output(self):
        big = make_dem(os.path.join(self.tmp.name, "big.tif"), w=3200, h=1700, void=False)   # several 1536 px tiles
        out = os.path.join(self.tmp.name, "partial.tif")
        feedback = CancelAfter(2)
        self.assertFalse(core.run(big, out, core.params_for_detail(0.5), feedback))
        self.assertGreater(len(feedback.progress), 0, "some tiles were computed before the cancellation")
        self.assertFalse(os.path.exists(out), "a cancelled run must not leave a partial file")

    def test_error_midway_removes_the_partial_output(self):
        big = make_dem(os.path.join(self.tmp.name, "big2.tif"), w=3200, h=1700, void=False)
        out = os.path.join(self.tmp.name, "broken.tif")

        class Boom(CancelAfter):
            def setProgress(self, value):  # noqa: N802
                super().setProgress(value)
                if len(self.progress) == 2:
                    raise ValueError("boom")

        with self.assertRaises(ValueError):
            core.run(big, out, core.params_for_detail(0.5), Boom(99))
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
