# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests du moteur TopoShape (numpy + GDAL, sans interface).

Lancement avec le Python de QGIS (voir DEVELOPMENT.md) :
    python-qgis.bat -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toposhape import core, detect  # noqa: E402

gdal.UseExceptions()


def make_dem(path, w=220, h=180, dtype=gdal.GDT_Int16, epsg=32633, pixel=90.0, void=True):
    """MNT synthetique : collines gaussiennes + (optionnel) zone sans donnee."""
    yy, xx = np.mgrid[0:h, 0:w]
    z = 300 + 400 * np.exp(-((xx - 70) ** 2 + (yy - 60) ** 2) / 900.0) + 250 * np.exp(-((xx - 150) ** 2 + (yy - 110) ** 2) / 500.0)
    z += 8 * np.sin(xx / 6.0) * np.cos(yy / 5.0)
    arr = z.astype(np.int16 if dtype == gdal.GDT_Int16 else np.float32)
    if void:
        arr[:20, :30] = 32767
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, dtype)
    ds.SetGeoTransform((500000.0, pixel, 0.0, 1000000.0, 0.0, -pixel))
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

    def test_detect_srtm(self):
        self.assertTrue(detect.check_srtm(self.dem)[0])
        bad = os.path.join(self.tmp.name, "rgb.tif")
        ds = gdal.GetDriverByName("GTiff").Create(bad, 50, 50, 3, gdal.GDT_Byte)
        ds.SetGeoTransform((0, 90, 0, 0, 0, -90))
        ds = None
        ok, why = detect.check_srtm(bad)
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_gray_output(self):
        out = os.path.join(self.tmp.name, "gray.tif")
        self.assertTrue(core.run(self.dem, out, core.params_for_detail(0.5)))
        arr, n = self.read("gray.tif")
        self.assertEqual(n, 1)
        self.assertEqual(arr.dtype, np.uint8)
        self.assertTrue((arr[:20, :30] == 0).all(), "la zone sans donnee doit rester a 0")
        valid = arr[30:, 40:]
        self.assertGreaterEqual(int(valid.min()), 1)
        self.assertGreater(int(valid.max()) - int(valid.min()), 30, "le relief doit etre contraste")

    def test_color_output_rgba(self):
        out = os.path.join(self.tmp.name, "color.tif")
        p = core.params_for_detail(0.5)
        p.mode, p.color_mix = "couleur", 1.0
        p.palette_stops = [(300.0, (0.2, 0.5, 0.2)), (500.0, (0.8, 0.7, 0.4)), (800.0, (1.0, 1.0, 1.0))]
        self.assertTrue(core.run(self.dem, out, p))
        arr, n = self.read("color.tif")
        self.assertEqual(n, 4)
        self.assertTrue((arr[3, :20, :30] == 0).all(), "alpha = 0 sur la zone sans donnee")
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
        self.assertTrue((core.adjust_image(a, p) >= a - 1e-6).all(), "gamma > 1 eclaircit")
        rgb = np.dstack([a, a * 0.5, a * 0.2])
        p = core.ReliefParams()
        p.saturation = -100
        out = core.adjust_image(rgb, p)
        self.assertTrue(np.allclose(out[..., 0], out[..., 1], atol=1e-5), "saturation -100 : gris")

    def test_palette_stops_colorize(self):
        p = core.ReliefParams()
        p.palette_stops = [(0.0, (0.0, 0.0, 0.0)), (1000.0, (1.0, 1.0, 1.0))]
        p.hypso, p.tint, p.relief_gain = 1.0, 0.0, 0.0
        g = np.full((4, 4), 0.5, np.float32)
        z = np.array([[0, 250, 500, 1000]] * 4, np.float32)
        rgb = core.colorize(g, z, p, 0.0, 1.0)
        self.assertLess(rgb[0, 0, 0], rgb[0, 3, 0], "plus haut = plus clair")

    def test_geographic_dem(self):
        geo = os.path.join(self.tmp.name, "geo.tif")
        make_dem(geo, epsg=4326, pixel=0.0008333)
        out = os.path.join(self.tmp.name, "geo_out.tif")
        self.assertTrue(core.run(geo, out, core.params_for_detail(0.3)))
        arr, _ = self.read("geo_out.tif")
        self.assertGreater(int(arr[40:, 40:].max()), int(arr[40:, 40:].min()))


if __name__ == "__main__":
    unittest.main()
