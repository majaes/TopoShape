# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Downloads SRTM tiles (no Qt: usable from a QgsTask thread and from the tests).

Source: AWS Open Data "Terrain Tiles" (Skadi), 1°×1° tiles at 1 arc-second (about 30 m) built from SRTM and other
elevation sources. It is public: no account, no token. Each tile is saved as ``<tile>.hgt`` (what GDAL reads as
SRTMHGT) in the folder chosen by the user."""

import gzip
import os
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "TopoShape-QGIS"
TILE_URL = "https://elevation-tiles-prod.s3.amazonaws.com/skadi/{ns}/{name}.hgt.gz"
SOURCE_LABEL = "AWS Terrain Tiles (SRTM 1″)"
CHUNK = 256 * 1024
HGT_SIZES = (3601 * 3601 * 2, 1201 * 1201 * 2)   # 1 arc-second and 3 arc-second tiles
MAX_REDIRECTS = 8


class DownloadError(Exception):
    """A tile could not be downloaded (message meant for the user)."""


class Cancelled(Exception):
    """The user cancelled the download."""


def tile_url(name):
    return TILE_URL.format(name=name, ns=name[:3])


def fetch(url, dest, progress=None, cancelled=None, opener=None, timeout=60):
    """Saves ``url`` to the file ``dest`` (written as ``dest.part`` then renamed). ``progress(done, total)`` and
    ``cancelled()`` are optional callbacks. Returns the number of bytes written."""
    opener = opener or urllib.request.build_opener()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (403, 404):
            raise DownloadError("This tile is not available on the server (%d)." % e.code)
        raise DownloadError("The server answered %d %s." % (e.code, e.reason))
    except (urllib.error.URLError, OSError) as e:
        raise DownloadError("Network error: %s" % getattr(e, "reason", e))

    part = dest + ".part"
    written = 0
    try:
        with response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            if "text/html" in (response.headers.get("Content-Type") or "").lower():
                raise DownloadError("The server returned a web page instead of the tile.")
            while True:
                if cancelled and cancelled():
                    raise Cancelled()
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                written += len(chunk)
                if progress:
                    progress(written, total)
        if total and written != total:
            raise DownloadError("Incomplete download (%d of %d bytes)." % (written, total))
        os.replace(part, dest)
    except BaseException:
        _remove(part)
        raise
    return written


def probe(url, opener=None, timeout=8):
    """Quick availability test of a source: (True, "") when the server answers, else (False, reason).
    A HEAD request is tried first, then a one-byte ranged GET for servers that refuse HEAD."""
    opener = opener or urllib.request.build_opener()
    reason = ""
    for method, headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        request = urllib.request.Request(url, method=method, headers=dict(headers, **{"User-Agent": USER_AGENT}))
        try:
            with opener.open(request, timeout=timeout) as response:
                if 200 <= response.status < 400:
                    return True, ""
                reason = "The server answered %d." % response.status
        except urllib.error.HTTPError as e:
            e.close()
            reason = "The server answered %d %s." % (e.code, e.reason)
            if e.code not in (400, 403, 405, 501):
                break
        except (urllib.error.URLError, OSError) as e:
            return False, "Network error: %s" % getattr(e, "reason", e)
    return False, reason


def check(opener=None):
    """Is the AWS Terrain Tiles server reachable? (a tile that always exists is asked for)"""
    return probe(tile_url("N45E006"), opener)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def extract_hgt(archive, name, dest_dir):
    """Unpacks the downloaded ``.hgt.gz`` into ``<dest_dir>/<name>.hgt`` and checks its size."""
    target = os.path.join(dest_dir, name + ".hgt")
    part = target + ".part"
    try:
        limit = max(HGT_SIZES)
        with gzip.open(archive, "rb") as src, open(part, "wb") as out:
            copied = 0
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                copied += len(chunk)
                if copied > limit:       # a corrupt or hostile archive must not fill the disk
                    raise DownloadError("The extracted file is larger than a tile.")
                out.write(chunk)
        if os.path.getsize(part) not in HGT_SIZES:
            raise DownloadError("The extracted file has an unexpected size.")
        os.replace(part, target)
    except (EOFError, OSError, gzip.BadGzipFile) as e:
        _remove(part)
        raise DownloadError("Unreadable archive: %s" % e)
    except BaseException:
        _remove(part)
        raise
    return target


def download_tile(name, dest_dir, progress=None, cancelled=None, skip_existing=True, opener=None):
    """Downloads one tile into ``dest_dir`` and returns the path of its ``.hgt`` file. Errors raise DownloadError,
    a cancellation raises Cancelled."""
    target = os.path.join(dest_dir, name + ".hgt")
    if skip_existing and os.path.isfile(target) and os.path.getsize(target) in HGT_SIZES:
        return target
    os.makedirs(dest_dir, exist_ok=True)
    archive = os.path.join(dest_dir, name + ".hgt.gz")
    fetch(tile_url(name), archive, progress, cancelled, opener)
    try:
        return extract_hgt(archive, name, dest_dir)
    finally:
        _remove(archive)
