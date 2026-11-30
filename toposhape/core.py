# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""
TopoShape - moteur de calcul (numpy + GDAL uniquement).

Aucune dependance a QGIS, a Qt ni a scipy : le module fonctionne a l'identique
dans QGIS 3.x (Qt5) et QGIS 4.x (Qt6) et peut etre teste en ligne de commande.

Principe : on fabrique un "relief revele" en combinant
  1. un ombrage multidirectionnel (eclairage principal + dispersion angulaire),
  2. un relief local (MNT - MNT lisse) normalise par le contraste local, ce qui
     fait ressortir les micro-formes (talwegs, meandres, rebords) meme dans les
     zones plates ou le signal SRTM est faible,
et on traite le raster par tuiles avec recouvrement pour supporter de tres
grandes images (ex. 9658 x 13857 pixels) sans saturer la memoire.
"""

import math
from dataclasses import dataclass

import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()

DEG_M_LAT = 110574.0   # metres par degre de latitude (approx. WGS84)
DEG_M_LON = 111320.0   # metres par degre de longitude a l'equateur


@dataclass
class ReliefParams:
    band: int = 1
    azimuth: float = 315.0       # direction du soleil, degres horaires depuis le nord
    altitude: float = 40.0       # hauteur du soleil au-dessus de l'horizon, degres
    spread: float = 90.0         # demi-ouverture des directions d'eclairage (0 = ombrage classique)
    n_dirs: int = 7              # nombre de directions d'eclairage
    z_factor: float = 1.0        # exageration verticale
    smooth: float = 0.0          # lissage preliminaire (rayon px) pour atténuer le bruit SRTM
    detail_radius: float = 6.0   # rayon (px) separant le relief "local" du relief regional
    local_mix: float = 0.45      # 0 = ombrage seul ... 1 = relief local seul
    contrast: float = 1.15       # gain final
    tile_size: int = 1536
    # --- mode couleur
    mode: str = "gris"           # "gris" (8 bits) ou "couleur" (RGBA)
    palette: str = "imhof"       # cle de PALETTES
    relief_gain: float = 0.8    # intensite du relief dans l'image couleur
    tint: float = 0.6            # teinte chaude (eclaire) / froide (ombre)
    hypso: float = 0.85          # intensite de la couleur d'altitude
    zmin: float = None           # altitudes de la palette (None = automatique, percentiles 1-99)
    zmax: float = None


# Palettes hypsometriques : (fraction de l'intervalle d'altitudes, (R, V, B) 0-1)
PALETTES = {
    "imhof": ("Alpin (Imhof)", [
        (0.00, (0.52, 0.62, 0.44)), (0.25, (0.70, 0.72, 0.48)), (0.50, (0.80, 0.68, 0.46)),
        (0.75, (0.64, 0.50, 0.40)), (0.90, (0.83, 0.80, 0.78)), (1.00, (0.96, 0.98, 1.00))]),
    "tropical": ("Tropical (forêt → hauteurs)", [
        (0.00, (0.20, 0.42, 0.24)), (0.30, (0.42, 0.60, 0.30)), (0.60, (0.78, 0.74, 0.42)),
        (0.85, (0.68, 0.50, 0.34)), (1.00, (0.92, 0.88, 0.84))]),
    "aride": ("Aride (désert)", [
        (0.00, (0.72, 0.64, 0.46)), (0.35, (0.86, 0.72, 0.52)), (0.70, (0.76, 0.52, 0.36)),
        (0.90, (0.56, 0.42, 0.35)), (1.00, (0.94, 0.92, 0.88))]),
    "classique": ("Classique (vert → jaune → brun)", [
        (0.00, (0.30, 0.55, 0.30)), (0.35, (0.75, 0.80, 0.45)), (0.65, (0.88, 0.75, 0.45)),
        (0.85, (0.60, 0.42, 0.30)), (1.00, (0.95, 0.95, 0.95))]),
}

WARM = np.array([1.00, 0.93, 0.78], np.float32)
COOL = np.array([0.62, 0.72, 0.92], np.float32)


def colorize(g, z, p, zmin, zmax):
    """g : relief gris [0,1] ; z : altitudes ; retourne RGB float32 (h, w, 3) dans [0,1]."""
    t = np.clip((z - zmin) / max(zmax - zmin, 1e-3), 0.0, 1.0)
    stops = PALETTES[p.palette][1]
    xs = [s[0] for s in stops]
    base = np.stack([np.interp(t, xs, [s[1][c] for s in stops]) for c in range(3)], axis=-1).astype(np.float32)
    base = 0.78 + float(p.hypso) * (base - 0.78)           # 0 = neutre, 1 = palette pleine
    s = (g - 0.5) * 2.0                                      # -1 (ombre) .. +1 (eclaire)
    f = 1.0 + 0.9 * float(p.relief_gain) * s * np.where(s > 0, 0.45, 0.9)
    sp = np.clip(s, 0, 1)[..., None]
    sn = np.clip(-s, 0, 1)[..., None]
    tint = 1.0 + float(p.tint) * (sp * (WARM - 1.0) + sn * (COOL - 1.0))
    return np.clip(base * f[..., None] * tint, 0.0, 1.0).astype(np.float32)


def auto_z_range(band, W, H, nodata):
    a = band.ReadAsArray(buf_xsize=min(W, 2000), buf_ysize=min(H, 2000)).astype(np.float32)
    ok = np.isfinite(a) & (a > -500.0) & (a < 9000.0)
    if nodata is not None:
        ok &= a != np.float32(nodata)
    if not ok.any():
        return 0.0, 1.0
    lo, hi = np.percentile(a[ok], [1, 99])
    return float(lo), float(max(hi, lo + 1.0))


LEVELS = {
    "faible": dict(detail_radius=12.0, local_mix=0.25, contrast=0.9, smooth=1.5),
    "moyen": dict(detail_radius=6.0, local_mix=0.45, contrast=1.15, smooth=0.0),
    "rugueux": dict(detail_radius=3.0, local_mix=0.65, contrast=1.5, smooth=0.0),
}


def params_for_level(level, band=1):
    """Parametres predefinis : 'faible' (relief doux), 'moyen', 'rugueux' (micro-relief marque)."""
    return ReliefParams(band=band, **LEVELS[level])


# --------------------------------------------------------------------------- #
#  Filtres
# --------------------------------------------------------------------------- #

def _box_axis0(a, r):
    """Moyenne glissante de demi-largeur r sur l'axe 0 (bords repliques)."""
    if r < 1:
        return a
    n = a.shape[0]
    p = np.pad(a, ((r, r), (0, 0)), mode="edge")
    c = np.cumsum(p, axis=0, dtype=np.float64)
    c = np.concatenate([np.zeros((1, a.shape[1]), np.float64), c], axis=0)
    w = 2 * r + 1
    return ((c[w:w + n] - c[:n]) / w).astype(np.float32)


def gaussian_blur(a, sigma):
    """Approximation gaussienne : 3 passes de moyenne glissante (separable, O(N))."""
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
#  Calcul sur une tuile
# --------------------------------------------------------------------------- #

def _fill_nodata(z, valid, sigma):
    """Remplit les trous par convolution normalisee (evite des falaises artificielles)."""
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
    z      : MNT (h, w) float32 en metres
    valid  : masque booleen des pixels valides
    dx, dy : taille de pixel en metres. dx peut etre un tableau (h, 1)
    Retourne un tableau float32 (h, w) dans [0, 1].
    """
    z = z * np.float32(p.z_factor)
    z = _fill_nodata(z, valid, max(8.0, p.detail_radius * 2.0))
    if p.smooth > 0.3:
        z = gaussian_blur(z, p.smooth)

    # --- gradients de Horn (p = dz/dx est, q = dz/dy nord)
    zp = np.pad(z, 1, mode="edge")
    dzdx = ((zp[:-2, 2:] + 2 * zp[1:-1, 2:] + zp[2:, 2:])
            - (zp[:-2, :-2] + 2 * zp[1:-1, :-2] + zp[2:, :-2])) / (8.0 * dx)
    dzdrow = ((zp[2:, :-2] + 2 * zp[2:, 1:-1] + zp[2:, 2:])
              - (zp[:-2, :-2] + 2 * zp[:-2, 1:-1] + zp[:-2, 2:])) / (8.0 * dy)
    gp = dzdx.astype(np.float32)
    gq = (-dzdrow).astype(np.float32)           # les lignes croissent vers le sud
    del zp, dzdx, dzdrow
    inv_norm = 1.0 / np.sqrt(1.0 + gp * gp + gq * gq)

    # --- ombrage multidirectionnel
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
    hs -= np.float32(cz)                         # centre sur 0 pour un terrain plat
    del gp, gq, inv_norm

    # --- relief local normalise par le contraste local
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
#  Traitement par tuiles
# --------------------------------------------------------------------------- #

def _pixel_sizes(ds):
    gt = ds.GetGeoTransform()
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


def run(src_path, dst_path, params=None, feedback=None):
    p = params or ReliefParams()
    src = gdal.Open(src_path)
    band = src.GetRasterBand(int(p.band))
    nodata = band.GetNoDataValue()
    W, H = src.RasterXSize, src.RasterYSize
    gt, geographic, rx_m, ry_m, _ = _pixel_sizes(src)

    color = p.mode == "couleur"
    if color:
        zmin, zmax = p.zmin, p.zmax
        if zmin is None or zmax is None:
            zmin, zmax = auto_z_range(band, W, H, nodata)

    drv = gdal.GetDriverByName("GTiff")
    opts = ["COMPRESS=LZW", "TILED=YES", "BLOCKXSIZE=256", "BLOCKYSIZE=256", "BIGTIFF=IF_SAFER"]
    if color:
        opts += ["PHOTOMETRIC=RGB", "ALPHA=YES"]
    dst = drv.Create(dst_path, W, H, 4 if color else 1, gdal.GDT_Byte, options=opts)
    dst.SetGeoTransform(gt)
    dst.SetProjection(src.GetProjection())
    ob = dst.GetRasterBand(1)
    if not color:
        ob.SetNoDataValue(0)

    m = margin_for(p)
    ts = max(256, int(p.tile_size))
    ntx, nty = math.ceil(W / ts), math.ceil(H / ts)
    total = ntx * nty
    done = 0

    for ty in range(nty):
        for tx in range(ntx):
            if feedback is not None and feedback.isCanceled():
                dst = None
                return False
            x0, y0 = tx * ts, ty * ts
            x1, y1 = min(W, x0 + ts), min(H, y0 + ts)
            rx0, ry0 = max(0, x0 - m), max(0, y0 - m)
            rx1, ry1 = min(W, x1 + m), min(H, y1 + m)
            arr = band.ReadAsArray(rx0, ry0, rx1 - rx0, ry1 - ry0).astype(np.float32)
            valid = np.isfinite(arr)
            if nodata is not None:
                valid &= arr != np.float32(nodata)
            # Les extrema aberrants SRTM (voids non declares) sont consideres invalides.
            valid &= (arr > -500.0) & (arr < 9000.0)

            # recouvrement manquant aux bords du raster : replication
            pl, pt = m - (x0 - rx0), m - (y0 - ry0)
            pr, pb = m - (rx1 - x1), m - (ry1 - y1)
            if pl or pt or pr or pb:
                arr = np.pad(arr, ((pt, pb), (pl, pr)), mode="edge")
                valid = np.pad(valid, ((pt, pb), (pl, pr)), mode="edge")

            if not valid[m:-m or None, m:-m or None].any():
                for b in range(1, dst.RasterCount + 1):
                    dst.GetRasterBand(b).WriteArray(np.zeros((y1 - y0, x1 - x0), np.uint8), x0, y0)
                done += 1
                if feedback is not None:
                    feedback.setProgress(100.0 * done / total)
                continue

            h = arr.shape[0]
            if geographic:
                rows = ry0 - pt + np.arange(h)
                lat = gt[3] + (rows + 0.5) * gt[5]
                dy = ry_m * DEG_M_LAT
                dx = (rx_m * DEG_M_LON * np.cos(np.radians(lat))).clip(min=1.0)
                dx = dx.reshape(-1, 1).astype(np.float32)
            else:
                dx, dy = rx_m, ry_m

            res = reveal_tile(arr, valid, dx, dy, p)
            core = res[m:m + (y1 - y0), m:m + (x1 - x0)]
            cv = valid[m:m + (y1 - y0), m:m + (x1 - x0)]
            if color:
                zc = arr[m:m + (y1 - y0), m:m + (x1 - x0)]
                rgb = colorize(core, np.where(cv, zc, zmin), p, zmin, zmax)
                for b in range(3):
                    ch = np.rint(rgb[..., b] * 255.0).astype(np.uint8)
                    ch[~cv] = 0
                    dst.GetRasterBand(b + 1).WriteArray(ch, x0, y0)
                dst.GetRasterBand(4).WriteArray(np.where(cv, 255, 0).astype(np.uint8), x0, y0)
            else:
                byte = np.clip(np.rint(1.0 + core * 254.0), 1, 255).astype(np.uint8)
                byte[~cv] = 0
                ob.WriteArray(byte, x0, y0)

            done += 1
            if feedback is not None:
                feedback.setProgress(100.0 * done / total)

    ob.FlushCache()
    dst.FlushCache()
    dst = None
    return True
