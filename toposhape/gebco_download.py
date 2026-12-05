# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""GEBCO global bathymetry + topography grid (15 arc-seconds, about 450 m), read by 1° cells without any account.

The official GEBCO_2026 grid is published by the British Oceanographic Data Centre on the CEDA archive as one netCDF
file (about 7 GB). The file is HDF5 inside, so only the needed rows are fetched with HTTP range requests (GDAL's
``/vsicurl/``): a 1° tile costs a few tens of MB of traffic, not the whole file. Several tiles of the same latitude
band share the same rows and are read together.

Row ``j`` of the grid is the j-th line from the SOUTH pole and column ``i`` the i-th cell from longitude -180°."""

import os

SOURCE_LABEL = "GEBCO_2026 Grid"
URL = "https://dap.ceda.ac.uk/bodc/gebco/global/gebco_2026/ice_surface_elevation/netcdf/GEBCO_2026.nc"
CELLS_PER_DEGREE = 240            # 15 arc-seconds
GRID_WIDTH, GRID_HEIGHT = 360 * CELLS_PER_DEGREE, 180 * CELLS_PER_DEGREE
ROWS_PER_READ = 2                 # rows fetched per request, between two checks for cancellation
TIMEOUT = "30"


class DownloadError(Exception):
    """A readable explanation for the user."""


class Cancelled(Exception):
    pass


def check(opener=None):
    """Is the GEBCO file reachable on the CEDA server? Returns (ok, reason)."""
    from . import srtm_download

    return srtm_download.probe(URL, opener)


def tile_path(name, folder):
    return os.path.join(folder, "GEBCO_%s.tif" % name)


def open_band(url=None):
    """Opens the elevation band of the GEBCO netCDF file remotely (replaced by a fake in the tests)."""
    from osgeo import gdal

    try:
        gdal.SetThreadLocalConfigOption("GDAL_HTTP_TIMEOUT", TIMEOUT)
        gdal.SetThreadLocalConfigOption("GDAL_HTTP_MAX_RETRY", "3")
        # the HDF5 driver is asked explicitly: the netCDF driver cannot read a remote file on Windows
        ds = gdal.OpenEx("/vsicurl/" + (url or URL), gdal.OF_RASTER, allowed_drivers=["HDF5"])
    except RuntimeError as e:
        raise DownloadError("Cannot reach the GEBCO server: %s" % e)
    if ds is None or ds.RasterCount < 1:
        raise DownloadError("Cannot reach the GEBCO server.")
    band = ds.GetRasterBand(1)
    if (ds.RasterXSize, ds.RasterYSize) != (GRID_WIDTH, GRID_HEIGHT):
        raise DownloadError("Unexpected GEBCO grid size %dx%d." % (ds.RasterXSize, ds.RasterYSize))
    band._dataset = ds        # keeps the dataset alive as long as the band is used
    return band


def _read(band, x, y, w, h):
    try:
        data = band.ReadAsArray(x, y, w, h)
    except RuntimeError as e:
        raise DownloadError("Network error while reading GEBCO: %s" % e)
    if data is None:
        raise DownloadError("Network error while reading GEBCO.")
    return data


def _write_tile(path, data, south, west):
    """data: 240 x 240 array, first row = SOUTH edge. Written as a north-up GeoTIFF (WGS84, Int16)."""
    from osgeo import gdal, osr

    tmp = path + ".part"
    try:
        ds = gdal.GetDriverByName("GTiff").Create(tmp, data.shape[1], data.shape[0], 1, gdal.GDT_Int16,
                                                  ["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"])
        if ds is None:
            raise DownloadError("Cannot write %s" % path)
        step = 1.0 / CELLS_PER_DEGREE
        ds.SetGeoTransform((west, step, 0.0, south + 1.0, 0.0, -step))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(4326)
        ds.SetProjection(srs.ExportToWkt())
        band = ds.GetRasterBand(1)
        band.WriteArray(data[::-1])
        band.SetDescription("Elevation (m), negative = depth")
        ds.FlushCache()
        ds = None
        os.replace(tmp, path)
    except RuntimeError as e:
        raise DownloadError("Cannot write %s: %s" % (path, e))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def download_tiles(names, folder, parse_tile, progress=None, cancelled=None, skip_existing=True, opener=None,
                   on_tile=None):
    """Cuts the 1° tiles ``names`` out of the GEBCO grid into ``folder`` (one GeoTIFF per tile).

    ``parse_tile`` maps a tile name to its (south, west) corner; ``progress(done, total)`` counts rows;
    ``on_tile(name, path)`` is called as soon as a tile is written. Returns the list of written paths.
    Raises DownloadError or Cancelled."""
    wanted = {}
    paths = []
    for name in names:
        corner = parse_tile(name)
        if corner is None:
            raise DownloadError("Not a tile name: %s" % name)
        path = tile_path(name, folder)
        if skip_existing and os.path.isfile(path) and os.path.getsize(path) > 0:
            paths.append(path)
            if on_tile:
                on_tile(name, path)
            continue
        wanted.setdefault(corner[0], []).append((corner[1], name, path))
    total = CELLS_PER_DEGREE * len(wanted)
    if not wanted:
        return paths
    try:
        return _download(wanted, paths, total, progress, cancelled, opener, on_tile)
    finally:
        from osgeo import gdal

        for key in ("GDAL_HTTP_TIMEOUT", "GDAL_HTTP_MAX_RETRY"):      # options of this worker thread only
            gdal.SetThreadLocalConfigOption(key, None)


def _download(wanted, paths, total, progress, cancelled, opener, on_tile):
    done = 0
    band = (opener or open_band)()
    for south in sorted(wanted):
        tiles = sorted(wanted[south])
        x0 = (tiles[0][0] + 180) * CELLS_PER_DEGREE
        x1 = (tiles[-1][0] + 181) * CELLS_PER_DEGREE
        y0 = (south + 90) * CELLS_PER_DEGREE
        rows = []
        for r in range(0, CELLS_PER_DEGREE, ROWS_PER_READ):
            if cancelled and cancelled():
                raise Cancelled()
            n = min(ROWS_PER_READ, CELLS_PER_DEGREE - r)
            rows.append(_read(band, x0, y0 + r, x1 - x0, n))
            done += n
            if progress:
                progress(done, total)
        import numpy as np

        strip = np.vstack(rows)
        for west, name, path in tiles:
            if cancelled and cancelled():
                raise Cancelled()
            c = (west + 180) * CELLS_PER_DEGREE - x0
            _write_tile(path, strip[:, c:c + CELLS_PER_DEGREE], south, west)
            paths.append(path)
            if on_tile:
                on_tile(name, path)
    return paths
