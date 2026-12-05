# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Detection of SRTM-like elevation rasters (GDAL only).

GDAL exception mode is deliberately left untouched: it is process-wide state shared with every other plugin, so this
module checks return values instead of calling ``gdal.UseExceptions()``.
"""

import contextlib
import os

import numpy as np
from osgeo import gdal, osr

_OK_TYPES = (gdal.GDT_Int16, gdal.GDT_UInt16, gdal.GDT_Int32, gdal.GDT_UInt32,
             gdal.GDT_Float32, gdal.GDT_Float64)

_CACHE = {}          # (path, mtime_ns, size) -> (ok, reason): the project's layers are re-checked on every refresh
_CACHE_MAX = 256


MAX_GEOGRAPHIC_PIXEL = 0.0045      # degrees: SRTM 1"/3" and the GEBCO grid (15" = 0.004167)
MIN_ELEVATION = -11500             # metres: the deepest sea floor is about -10 935 m


@contextlib.contextmanager
def _quiet():
    """Silences GDAL error output while probing arbitrary files (the handler stack is thread-local)."""
    gdal.PushErrorHandler("CPLQuietErrorHandler")
    try:
        yield
    finally:
        gdal.PopErrorHandler()


def is_rotated(gt):
    """True when the geotransform has rotation/shear terms (not supported by the engine)."""
    ref = abs(gt[1]) or 1.0
    return abs(gt[2]) > 1e-9 * ref or abs(gt[4]) > 1e-9 * ref


def check_srtm(path):
    """Returns (ok, reason). An SRTM DEM has one numeric band, plausible elevations and 10-200 m pixels
    (or 0.00005-0.002 degrees). GEBCO grids (15 arc-seconds, depths down to -11 000 m) are accepted too.
    Results are cached per file (path, modification time, size)."""
    if not path or not os.path.isfile(path):
        return False, "file not found"
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return False, "file not found"
    if key in _CACHE:
        return _CACHE[key]
    result = _check_uncached(path)
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.clear()
    _CACHE[key] = result
    return result


def _check_uncached(path):
    with _quiet():
        ds = gdal.Open(path)
        if ds is None:
            return False, "unreadable format"
        if ds.RasterCount != 1:
            return False, "the raster must have a single band"
        b = ds.GetRasterBand(1)
        if b.DataType not in _OK_TYPES:
            return False, "non-elevation data type"
        if b.GetColorTable() is not None:
            return False, "palette-based raster (not elevation)"

        gt = ds.GetGeoTransform()
        if is_rotated(gt):
            return False, "rotated raster (not supported)"
        srs = osr.SpatialReference(wkt=ds.GetProjection()) if ds.GetProjection() else None
        px = abs(gt[1])
        if srs is not None and srs.IsGeographic():
            if not (0.00005 <= px <= MAX_GEOGRAPHIC_PIXEL):
                return False, "resolution incompatible with SRTM"
        else:
            try:
                unit = float(srs.GetLinearUnits()) if srs is not None else 1.0
            except (TypeError, ValueError):
                unit = 1.0
            if not (10.0 <= px * unit <= 200.0):
                return False, "resolution incompatible with SRTM"

        n = 160
        a = b.ReadAsArray(buf_xsize=min(ds.RasterXSize, n), buf_ysize=min(ds.RasterYSize, n))
        if a is None:
            return False, "unreadable format"
        a = a.astype(np.float64)
        nd = b.GetNoDataValue()
        valid = np.isfinite(a) & (a > -32000)
        if nd is not None:
            valid &= a != nd
        if valid.mean() < 0.01:
            return False, "no valid values"
        v = a[valid]
        if v.min() < MIN_ELEVATION or v.max() > 9000:
            return False, "values outside the elevation range"
        if v.max() - v.min() < 1:
            return False, "constant raster"
    return True, ""


def crs_label(path):
    """“AUTH:CODE - name” of the raster's CRS, or an empty string."""
    with _quiet():
        ds = gdal.Open(path)
        if ds is None or not ds.GetProjection():
            return ""
        srs = osr.SpatialReference(wkt=ds.GetProjection())
        code = srs.GetAuthorityCode(None)
        auth = srs.GetAuthorityName(None)
        name = srs.GetName() or ""
        return "%s:%s - %s" % (auth, code, name) if code else name
