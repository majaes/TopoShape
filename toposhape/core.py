# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""
TopoShape computation engine (NumPy + GDAL only).

No dependency on QGIS, Qt or SciPy: the module behaves identically in QGIS 3.x (Qt5) and QGIS 4.x (Qt6) and can be
tested from the command line.

Principle: a "revealed relief" is built by combining
  1. a multidirectional hillshade (main light + angular spread),
  2. a local relief (DEM - smoothed DEM) normalized by the local contrast, which brings out micro-forms (valleys,
     meanders, escarpments) even on flat terrain where the SRTM signal is weak,
and the raster is processed in overlapping tiles so that very large images (e.g. 9658 x 13857 pixels) fit in memory.

GDAL exception mode is deliberately left untouched (it is process-wide state shared with every other plugin):
GDAL return values are checked explicitly and reported as RasterError.
"""

import contextlib
import dataclasses
import gc
import logging
import math
import os
from dataclasses import dataclass

import numpy as np
from osgeo import gdal, osr

from .detect import is_rotated

LOG = logging.getLogger("toposhape")


class RasterError(RuntimeError):
    """A GDAL operation (open, read, create) failed."""


def _gdal_error(what):
    return RasterError("%s (%s)" % (what, (gdal.GetLastErrorMsg() or "unknown GDAL error").strip()))


def _open(path):
    ds = gdal.Open(path)
    if ds is None:
        raise _gdal_error("Cannot open raster %s" % path)
    return ds


def _read(band, *args, **kwargs):
    arr = band.ReadAsArray(*args, **kwargs)
    if arr is None:
        raise _gdal_error("Cannot read raster data")
    return arr


def _create(driver, path, width, height, bands, options):
    ds = driver.Create(path, width, height, bands, gdal.GDT_Byte, options=options)
    if ds is None:
        raise _gdal_error("Cannot create output raster %s" % path)
    return ds


def _remove_partial(path):
    """Deletes an unfinished output file (and its sidecar), ignoring failures."""
    gc.collect()   # makes sure the GDAL dataset handle is closed before deleting on Windows
    for f in (path, path + ".aux.xml"):
        with contextlib.suppress(OSError):
            os.remove(f)


# Elevations outside this span (metres) are undeclared voids (SRTM voids are -32768); GEBCO goes down to -10 900
MIN_VALID_Z, MAX_VALID_Z = -11500.0, 9000.0
DEG_M_LAT = 110574.0   # meters per degree of latitude (approx. WGS84)
DEG_M_LON = 111320.0   # meters per degree of longitude at the equator


@dataclass
class ReliefParams:
    band: int = 1
    azimuth: float = 315.0       # sun direction, degrees clockwise from north
    altitude: float = 40.0       # sun height above the horizon, degrees
    spread: float = 90.0         # half-opening of the lighting directions (0 = classic hillshade)
    n_dirs: int = 7              # number of lighting directions
    z_factor: float = 1.0        # vertical exaggeration
    smooth: float = 0.0          # pre-smoothing (radius in px) to attenuate SRTM noise
    detail_radius: float = 6.0   # radius (px) separating the "local" relief from the regional relief
    local_mix: float = 0.45      # 0 = hillshade only ... 1 = local relief only
    contrast: float = 1.15       # final gain
    tile_size: int = 1536
    # --- color mode
    mode: str = "gris"           # "gris" (8-bit gray) or "couleur" (RGBA)
    palette: str = "imhof"       # key of PALETTES
    color_mix: float = 1.0       # 0 = gray relief ... 1 = full color (color mode)
    relief_gain: float = 0.8   # relief intensity in the color image
    tint: float = 0.6            # warm (lit) / cool (shaded) tint
    hypso: float = 0.85          # intensity of the elevation color
    zmin: float = None           # palette elevations (None = automatic, percentiles 1-99)
    zmax: float = None
    # --- image adjustments (applied after the computation, in gray and in color)
    brightness: float = 0.0      # -100..100
    img_contrast: float = 0.0    # -100..100
    saturation: float = 0.0      # -100..100
    gamma: float = 1.0           # 0.1..10
    invert: bool = False
    palette_stops: list = None  # [(elevation_m, (r, g, b) 0-1), ...]; takes precedence over `palette`


# Hypsometric palettes: (fraction of the elevation range, (R, G, B) 0-1)
PALETTES = {
    "imhof": ("Alpine (Imhof)", [
        (0.00, (0.52, 0.62, 0.44)), (0.25, (0.70, 0.72, 0.48)), (0.50, (0.80, 0.68, 0.46)),
        (0.75, (0.64, 0.50, 0.40)), (0.90, (0.83, 0.80, 0.78)), (1.00, (0.96, 0.98, 1.00))]),
    "tropical": ("Tropical (forest → highlands)", [
        (0.00, (0.20, 0.42, 0.24)), (0.30, (0.42, 0.60, 0.30)), (0.60, (0.78, 0.74, 0.42)),
        (0.85, (0.68, 0.50, 0.34)), (1.00, (0.92, 0.88, 0.84))]),
    "aride": ("Arid (desert)", [
        (0.00, (0.72, 0.64, 0.46)), (0.35, (0.86, 0.72, 0.52)), (0.70, (0.76, 0.52, 0.36)),
        (0.90, (0.56, 0.42, 0.35)), (1.00, (0.94, 0.92, 0.88))]),
    "classique": ("Classic (green → yellow → brown)", [
        (0.00, (0.30, 0.55, 0.30)), (0.35, (0.75, 0.80, 0.45)), (0.65, (0.88, 0.75, 0.45)),
        (0.85, (0.60, 0.42, 0.30)), (1.00, (0.95, 0.95, 0.95))]),
}

WARM = np.array([1.00, 0.93, 0.78], np.float32)
COOL = np.array([0.62, 0.72, 0.92], np.float32)


def colorize(g, z, p, zmin, zmax):
    """g: gray relief [0,1]; z: elevations; returns float32 RGB (h, w, 3) in [0,1]."""
    if p.palette_stops:     # configured palette: absolute elevations (m) -> color
        pts = sorted(p.palette_stops, key=lambda s: s[0])
        xs = [float(s[0]) for s in pts]
        base = np.stack([np.interp(z, xs, [float(s[1][c]) for s in pts]) for c in range(3)],
                        axis=-1).astype(np.float32)
    else:                   # preset palette: fractions of the [zmin, zmax] range
        t = np.clip((z - zmin) / max(zmax - zmin, 1e-3), 0.0, 1.0)
        stops = PALETTES[p.palette][1]
        xs = [s[0] for s in stops]
        base = np.stack([np.interp(t, xs, [s[1][c] for s in stops]) for c in range(3)],
                        axis=-1).astype(np.float32)
    base = 0.78 + float(p.hypso) * (base - 0.78)           # 0 = neutral, 1 = full palette
    s = (g - 0.5) * 2.0                                      # -1 (shade) .. +1 (lit)
    f = 1.0 + 0.9 * float(p.relief_gain) * s * np.where(s > 0, 0.45, 0.9)
    sp = np.clip(s, 0, 1)[..., None]
    sn = np.clip(-s, 0, 1)[..., None]
    tint = 1.0 + float(p.tint) * (sp * (WARM - 1.0) + sn * (COOL - 1.0))
    rgb = np.clip(base * f[..., None] * tint, 0.0, 1.0)
    mix = min(1.0, max(0.0, float(p.color_mix)))
    if mix < 1.0:   # gradual blend between the gray relief (0) and the color (1)
        rgb = g[..., None] * (1.0 - mix) + rgb * mix
    return rgb.astype(np.float32)


def auto_z_range(band, W, H, nodata):
    a = _read(band, buf_xsize=min(W, 2000), buf_ysize=min(H, 2000)).astype(np.float32)
    ok = np.isfinite(a) & (a > MIN_VALID_Z) & (a < MAX_VALID_Z)
    if nodata is not None:
        ok &= a != np.float32(nodata)
    if not ok.any():
        return 0.0, 1.0
    lo, hi = np.percentile(a[ok], [1, 99])
    return float(lo), float(max(hi, lo + 1.0))


def source_zrange(src_path, band=1):
    """Elevation range (1st-99th percentiles) of a raster file: the default span of the elevation palette."""
    ds = _open(src_path)
    b = ds.GetRasterBand(int(band))
    return auto_z_range(b, ds.RasterXSize, ds.RasterYSize, b.GetNoDataValue())


LEVELS = {
    "faible": dict(detail_radius=12.0, local_mix=0.25, contrast=0.9, smooth=1.5),
    "moyen": dict(detail_radius=6.0, local_mix=0.45, contrast=1.15, smooth=0.0),
}


def params_for_level(level, band=1):
    """Preset parameters: 'faible' (soft relief) or 'moyen'."""
    return ReliefParams(band=band, **LEVELS[level])


def params_for_detail(t, band=1):
    """Continuous detail level: t=0 -> 'faible', t=1 -> 'moyen' (linear interpolation)."""
    t = min(1.0, max(0.0, float(t)))
    a, b = LEVELS["faible"], LEVELS["moyen"]
    return ReliefParams(band=band, **{k: a[k] + (b[k] - a[k]) * t for k in a})


# --------------------------------------------------------------------------- #
#  Filters
# --------------------------------------------------------------------------- #

def _box_axis0(a, r):
    """Moving average of half-width r along axis 0 (replicated edges)."""
    if r < 1:
        return a
    n = a.shape[0]
    p = np.pad(a, ((r, r), (0, 0)), mode="edge")
    c = np.cumsum(p, axis=0, dtype=np.float64)
    c = np.concatenate([np.zeros((1, a.shape[1]), np.float64), c], axis=0)
    w = 2 * r + 1
    return ((c[w:w + n] - c[:n]) / w).astype(np.float32)


def gaussian_blur(a, sigma):
    """Gaussian approximation: 3 passes of moving average (separable, O(N))."""
    if sigma <= 0.3:
        return a
    w_ideal = math.sqrt(12.0 * sigma * sigma / 3.0 + 1.0)
    r = max(1, int(round((w_ideal - 1.0) / 2.0)))
    out = a
    for _ in range(3):
        out = _box_axis0(out, r)
        out = _box_axis0(out.T, r).T
    return np.ascontiguousarray(out)


def margin_for(params):
    big = max(params.detail_radius * 4.0, params.smooth)
    return int(math.ceil(3.0 * big)) + 3


# --------------------------------------------------------------------------- #
#  Computation on one tile
# --------------------------------------------------------------------------- #

def _fill_nodata(z, valid, sigma):
    """Fills the holes by normalized convolution (avoids artificial cliffs)."""
    if valid.all():
        return z
    m = valid.astype(np.float32)
    num = gaussian_blur(np.where(valid, z, 0.0).astype(np.float32), sigma)
    den = gaussian_blur(m, sigma)
    fill = np.where(den > 1e-4, num / np.maximum(den, 1e-4), np.nan)
    mean = float(z[valid].mean()) if valid.any() else 0.0
    fill = np.where(np.isnan(fill), mean, fill)
    return np.where(valid, z, fill).astype(np.float32)


def reveal_tile(z, valid, dx, dy, p):
    """
    z      : DEM (h, w) float32 in meters
    valid  : boolean mask of valid pixels
    dx, dy : pixel size in meters. dx may be an array (h, 1)
    Returns a float32 array (h, w) in [0, 1].
    """
    z = z * np.float32(p.z_factor)
    z = _fill_nodata(z, valid, max(8.0, p.detail_radius * 2.0))
    if p.smooth > 0.3:
        z = gaussian_blur(z, p.smooth)

    # --- Horn gradients (p = dz/dx east, q = dz/dy north)
    zp = np.pad(z, 1, mode="edge")
    dzdx = ((zp[:-2, 2:] + 2 * zp[1:-1, 2:] + zp[2:, 2:])
            - (zp[:-2, :-2] + 2 * zp[1:-1, :-2] + zp[2:, :-2])) / (8.0 * dx)
    dzdrow = ((zp[2:, :-2] + 2 * zp[2:, 1:-1] + zp[2:, 2:])
              - (zp[:-2, :-2] + 2 * zp[:-2, 1:-1] + zp[:-2, 2:])) / (8.0 * dy)
    gp = dzdx.astype(np.float32)
    gq = (-dzdrow).astype(np.float32)           # rows increase towards the south
    del zp, dzdx, dzdrow
    inv_norm = 1.0 / np.sqrt(1.0 + gp * gp + gq * gq)

    # --- multidirectional hillshade
    zen = math.radians(90.0 - p.altitude)
    sz, cz = math.sin(zen), math.cos(zen)
    n = max(1, int(p.n_dirs))
    if n == 1 or p.spread <= 0:
        offs = [0.0]
        wts = [1.0]
    else:
        offs = [-p.spread + 2.0 * p.spread * i / (n - 1) for i in range(n)]
        wts = [0.35 + 0.65 * math.cos(math.radians(o) * 90.0 / max(p.spread, 90.0)) ** 2
               for o in offs]
    wsum = sum(wts)
    hs = np.zeros_like(gp)
    for off, wt in zip(offs, wts):
        az = math.radians(p.azimuth + off)
        lx, ly = sz * math.sin(az), sz * math.cos(az)
        s = (cz - gp * lx - gq * ly) * inv_norm
        np.maximum(s, 0.0, out=s)
        hs += np.float32(wt / wsum) * s
    hs -= np.float32(cz)                         # centered on 0 for flat terrain
    del gp, gq, inv_norm

    # --- local relief normalized by the local contrast
    r = max(1.0, p.detail_radius)
    lrm = z - gaussian_blur(z, r)
    scale = np.sqrt(gaussian_blur(lrm * lrm, r * 4.0))
    floor = max(0.25, 0.02 * float(np.percentile(scale, 90))) if scale.size else 0.25
    local = np.tanh(1.2 * lrm / (scale + floor))

    mix = min(1.0, max(0.0, p.local_mix))
    comb = (1.0 - mix) * (2.4 * hs) + mix * (0.9 * local + 1.6 * hs)
    out = 0.5 + 0.5 * np.tanh(p.contrast * comb)
    return out.astype(np.float32)


# --------------------------------------------------------------------------- #
#  Tile processing
# --------------------------------------------------------------------------- #

def _pixel_sizes(ds):
    gt = ds.GetGeoTransform()
    if is_rotated(gt):
        raise RasterError("Rotated rasters are not supported")
    srs = osr.SpatialReference(wkt=ds.GetProjection()) if ds.GetProjection() else None
    rx, ry = abs(gt[1]), abs(gt[5])
    geographic = bool(srs is not None and srs.IsGeographic())
    if geographic:
        return gt, True, rx, ry, 1.0
    unit = 1.0
    if srs is not None:
        try:
            unit = float(srs.GetLinearUnits()) or 1.0
        except Exception:
            unit = 1.0
    return gt, False, rx * unit, ry * unit, unit


def _spacing(geographic, gt, rx_m, ry_m, first_row, h, scale=1.0):
    """Pixel size (dx, dy) in meters; dx is an (h, 1) array for geographic coordinates.
    first_row: index (may be fractional) of the first row of the array in the raster."""
    if geographic:
        rows = first_row + np.arange(h) * scale
        lat = gt[3] + (rows + 0.5) * gt[5]
        dy = ry_m * DEG_M_LAT * scale
        dx = (rx_m * DEG_M_LON * scale * np.cos(np.radians(lat))).clip(min=1.0)
        return dx.reshape(-1, 1).astype(np.float32), dy
    return rx_m * scale, ry_m * scale


def adjust_image(a, p):
    """Brightness / contrast / saturation / gamma / inversion applied to the final image.
    a: float32 array in [0, 1], gray (h, w) or RGB (h, w, 3)."""
    if not (p.gamma != 1.0 or p.brightness or p.img_contrast or p.saturation or p.invert):
        return a
    a = np.clip(a, 0.0, 1.0)
    if p.gamma != 1.0:
        a = np.power(a, 1.0 / max(float(p.gamma), 0.01))
    if p.img_contrast:
        c = float(p.img_contrast)
        k = 1.0 + c / 100.0 if c < 0 else 1.0 + 2.0 * c / 100.0
        a = (a - 0.5) * k + 0.5
    if p.brightness:
        a = a + float(p.brightness) / 100.0 * 0.5
    if p.saturation and a.ndim == 3:
        lum = (a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114)[..., None]
        a = lum + (a - lum) * (1.0 + float(p.saturation) / 100.0)
    a = np.clip(a, 0.0, 1.0)
    if p.invert:
        a = 1.0 - a
    return a.astype(np.float32)


def _bands(res, arr, valid, m, rows, cols, p, zmin, zmax):
    """Converts a tile result to uint8 bands (1 in gray, 4 RGBA in color)."""
    core_g = res[m:m + rows, m:m + cols]
    cv = valid[m:m + rows, m:m + cols]
    if p.mode == "couleur":
        zc = arr[m:m + rows, m:m + cols]
        rgb = adjust_image(colorize(core_g, np.where(cv, zc, zmin), p, zmin, zmax), p)
        out = []
        for b in range(3):
            ch = np.rint(rgb[..., b] * 255.0).astype(np.uint8)
            ch[~cv] = 0
            out.append(ch)
        out.append(np.where(cv, 255, 0).astype(np.uint8))
        return out
    byte = np.clip(np.rint(1.0 + adjust_image(core_g, p) * 254.0), 1, 255).astype(np.uint8)
    byte[~cv] = 0
    return [byte]


def _valid_mask(arr, nodata):
    valid = np.isfinite(arr)
    if nodata is not None:
        valid &= arr != np.float32(nodata)
    # Out-of-range values (undeclared voids) are treated as invalid; the sea floor of GEBCO grids is valid.
    return valid & (arr > MIN_VALID_Z) & (arr < MAX_VALID_Z)


def run(src_path, dst_path, params=None, feedback=None):
    """Computes the full relief image. Returns True when finished, False when cancelled. An unfinished output file
    (cancellation or error) is deleted. Raises RasterError when GDAL cannot open, read or create a file."""
    p = params or ReliefParams()
    src = _open(src_path)
    band = src.GetRasterBand(int(p.band))
    nodata = band.GetNoDataValue()
    W, H = src.RasterXSize, src.RasterYSize
    gt, geographic, rx_m, ry_m, _ = _pixel_sizes(src)

    color = p.mode == "couleur"
    zmin = zmax = 0.0
    if color and not p.palette_stops:
        zmin, zmax = p.zmin, p.zmax
        if zmin is None or zmax is None:
            zmin, zmax = auto_z_range(band, W, H, nodata)

    opts = ["COMPRESS=LZW", "TILED=YES", "BLOCKXSIZE=256", "BLOCKYSIZE=256", "BIGTIFF=IF_SAFER"]
    if color:
        opts += ["PHOTOMETRIC=RGB", "ALPHA=YES"]
    dst = _create(gdal.GetDriverByName("GTiff"), dst_path, W, H, 4 if color else 1, opts)
    finished = False
    try:
        dst.SetGeoTransform(gt)
        dst.SetProjection(src.GetProjection())
        if not color:
            dst.GetRasterBand(1).SetNoDataValue(0)

        m = margin_for(p)
        ts = max(256, int(p.tile_size))
        ntx, nty = math.ceil(W / ts), math.ceil(H / ts)
        total = ntx * nty
        done = 0

        for ty in range(nty):
            for tx in range(ntx):
                if feedback is not None and feedback.isCanceled():
                    return False
                x0, y0 = tx * ts, ty * ts
                x1, y1 = min(W, x0 + ts), min(H, y0 + ts)
                rx0, ry0 = max(0, x0 - m), max(0, y0 - m)
                rx1, ry1 = min(W, x1 + m), min(H, y1 + m)
                arr = _read(band, rx0, ry0, rx1 - rx0, ry1 - ry0).astype(np.float32)
                valid = _valid_mask(arr, nodata)

                # missing overlap at the raster edges: replicate
                pl, pt = m - (x0 - rx0), m - (y0 - ry0)
                pr, pb = m - (rx1 - x1), m - (ry1 - y1)
                if pl or pt or pr or pb:
                    arr = np.pad(arr, ((pt, pb), (pl, pr)), mode="edge")
                    valid = np.pad(valid, ((pt, pb), (pl, pr)), mode="edge")

                rows, cols = y1 - y0, x1 - x0
                if not valid[m:m + rows, m:m + cols].any():
                    for b in range(1, dst.RasterCount + 1):
                        dst.GetRasterBand(b).WriteArray(np.zeros((rows, cols), np.uint8), x0, y0)
                else:
                    dx, dy = _spacing(geographic, gt, rx_m, ry_m, ry0 - pt, arr.shape[0])
                    res = reveal_tile(arr, valid, dx, dy, p)
                    for i, ch in enumerate(_bands(res, arr, valid, m, rows, cols, p, zmin, zmax)):
                        dst.GetRasterBand(i + 1).WriteArray(ch, x0, y0)

                done += 1
                if feedback is not None:
                    feedback.setProgress(100.0 * done / total)

        dst.FlushCache()
        finished = True
        return True
    finally:
        dst = None
        if not finished:
            _remove_partial(dst_path)


def source_info(src_path):
    """(geotransform, WKT, width, height) of a raster."""
    ds = _open(src_path)
    return ds.GetGeoTransform(), ds.GetProjection(), ds.RasterXSize, ds.RasterYSize


def _frame(arr, valid, cx0, cy0, cw, ch, m):
    """Crops/pads (replication) so that the core (cx0, cy0, cw, ch) starts at (m, m)
    with a margin m on every side."""
    if cx0 > m:
        arr, valid, cx0 = arr[:, cx0 - m:], valid[:, cx0 - m:], m
    if cy0 > m:
        arr, valid, cy0 = arr[cy0 - m:, :], valid[cy0 - m:, :], m
    pl, pt = m - cx0, m - cy0
    pr = max(0, m - (arr.shape[1] - cx0 - cw))
    pb = max(0, m - (arr.shape[0] - cy0 - ch))
    if pl or pt or pr or pb:
        arr = np.pad(arr, ((pt, pb), (pl, pr)), mode="edge")
        valid = np.pad(valid, ((pt, pb), (pl, pr)), mode="edge")
    return arr, valid


def render_window(src_path, dst_path, params, win, max_px=600000, zrange=None):
    """Quick preview: computes the relief for the window win=(x0, y0, w, h) in source pixels.
    A window larger than max_px pixels is subsampled (radius and smoothing adapted).
    Returns True when a file was written."""
    src = _open(src_path)
    band = src.GetRasterBand(int(params.band))
    nodata = band.GetNoDataValue()
    W, H = src.RasterXSize, src.RasterYSize
    gt, geographic, rx_m, ry_m, _ = _pixel_sizes(src)
    x0, y0, w, h = [int(v) for v in win]
    x1, y1 = min(W, x0 + w), min(H, y0 + h)
    x0, y0 = max(0, x0), max(0, y0)
    w, h = x1 - x0, y1 - y0
    if w < 2 or h < 2:
        return False

    f = max(1.0, math.sqrt(w * h / float(max_px)))
    p = params
    if f > 1.0:
        p = dataclasses.replace(params, detail_radius=max(1.0, params.detail_radius / f),
                                smooth=params.smooth / f)
    color = p.mode == "couleur"
    zmin = zmax = 0.0
    if color and not p.palette_stops:
        zmin, zmax = p.zmin, p.zmax
        if zmin is None or zmax is None:
            zmin, zmax = zrange if zrange else auto_z_range(band, W, H, nodata)

    m = margin_for(p)
    mpx = int(math.ceil(m * f))
    ex0, ey0 = max(0, x0 - mpx), max(0, y0 - mpx)
    ex1, ey1 = min(W, x1 + mpx), min(H, y1 + mpx)
    ew, eh = ex1 - ex0, ey1 - ey0
    if f > 1.0:
        bw, bh = max(2, int(round(ew / f))), max(2, int(round(eh / f)))
        try:
            arr = _read(band, ex0, ey0, ew, eh, buf_xsize=bw, buf_ysize=bh, resample_alg=gdal.GRIORA_Average)
        except TypeError:
            arr = _read(band, ex0, ey0, ew, eh, buf_xsize=bw, buf_ysize=bh)
    else:
        arr = _read(band, ex0, ey0, ew, eh)
        bw, bh = ew, eh
    arr = arr.astype(np.float32)
    valid = _valid_mask(arr, nodata)
    fx, fy = ew / float(bw), eh / float(bh)

    cx0, cy0 = int(round((x0 - ex0) / fx)), int(round((y0 - ey0) / fy))
    cw, ch = max(1, int(round(w / fx))), max(1, int(round(h / fy)))
    cw, ch = min(cw, bw - cx0), min(ch, bh - cy0)
    arr, valid = _frame(arr, valid, cx0, cy0, cw, ch, m)

    first_row = ey0 + cy0 * fy - m * fy
    dx, dy = _spacing(geographic, gt, rx_m, ry_m, first_row, arr.shape[0], fy)
    if not geographic:
        dx, dy = rx_m * fx, ry_m * fy
    res = reveal_tile(arr, valid, dx, dy, p)
    bands = _bands(res, arr, valid, m, ch, cw, p, zmin, zmax)

    opts = ["COMPRESS=NONE"] + (["PHOTOMETRIC=RGB", "ALPHA=YES"] if color else [])
    out = _create(gdal.GetDriverByName("GTiff"), dst_path, cw, ch, len(bands), opts)
    ok = False
    try:
        out.SetGeoTransform((gt[0] + (ex0 + cx0 * fx) * gt[1], gt[1] * fx, 0.0,
                             gt[3] + (ey0 + cy0 * fy) * gt[5], 0.0, gt[5] * fy))
        out.SetProjection(src.GetProjection())
        if not color:
            out.GetRasterBand(1).SetNoDataValue(0)
        for i, b in enumerate(bands):
            out.GetRasterBand(i + 1).WriteArray(b)
        out.FlushCache()
        ok = True
    finally:
        out = None
        if not ok:
            _remove_partial(dst_path)
    return True
