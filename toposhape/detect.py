# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Detection des rasters de type MNT SRTM (altitudes) - GDAL uniquement."""

import os

import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()

_OK_TYPES = (gdal.GDT_Int16, gdal.GDT_UInt16, gdal.GDT_Int32, gdal.GDT_UInt32,
             gdal.GDT_Float32, gdal.GDT_Float64)


def check_srtm(path):
    """Retourne (ok, raison). Un MNT SRTM : 1 bande numerique, altitudes plausibles,
    pixel de 10 a 200 m (ou 0.00005 a 0.002 deg)."""
    if not path or not os.path.isfile(path):
        return False, "fichier introuvable"
    try:
        ds = gdal.Open(path)
    except Exception:
        return False, "format non lisible"
    if ds is None or ds.RasterCount != 1:
        return False, "le raster doit avoir une seule bande"
    b = ds.GetRasterBand(1)
    if b.DataType not in _OK_TYPES:
        return False, "type de donnees non altimetrique"
    if b.GetColorTable() is not None:
        return False, "raster a palette (non altimetrique)"

    gt = ds.GetGeoTransform()
    srs = osr.SpatialReference(wkt=ds.GetProjection()) if ds.GetProjection() else None
    px = abs(gt[1])
    if srs is not None and srs.IsGeographic():
        if not (0.00005 <= px <= 0.002):
            return False, "resolution incompatible avec SRTM"
    else:
        unit = 1.0
        try:
            unit = float(srs.GetLinearUnits()) if srs is not None else 1.0
        except Exception:
            pass
        if not (10.0 <= px * unit <= 200.0):
            return False, "resolution incompatible avec SRTM"

    n = 160
    a = b.ReadAsArray(buf_xsize=min(ds.RasterXSize, n), buf_ysize=min(ds.RasterYSize, n)).astype(np.float64)
    nd = b.GetNoDataValue()
    valid = np.isfinite(a) & (a > -32000)
    if nd is not None:
        valid &= a != nd
    if valid.mean() < 0.01:
        return False, "aucune valeur valide"
    v = a[valid]
    if v.min() < -500 or v.max() > 9000:
        return False, "valeurs hors plage d'altitudes"
    if v.max() - v.min() < 1:
        return False, "raster constant"
    return True, ""


def crs_label(path):
    try:
        ds = gdal.Open(path)
        srs = osr.SpatialReference(wkt=ds.GetProjection())
        code = srs.GetAuthorityCode(None)
        auth = srs.GetAuthorityName(None)
        name = srs.GetName()
        return "%s:%s - %s" % (auth, code, name) if code else name
    except Exception:
        return ""
