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


def probe(url, opener=None, timeout=4, deadline=9):
    """Quick availability test of a source, never longer than ``deadline`` seconds.

    Returns (True, "") when the server answers and looks healthy, (False, reason) when it is clearly down (no
    connection, 404/410, 5xx) and (None, reason) when nothing could be decided in time (slow link, DNS stall): the
    caller then lets the download try. A HEAD request is made first; some servers (CEDA, behind certain networks) answer
    it with a 500 although the file downloads fine, so a failed HEAD is confirmed by a one-byte ranged GET before the
    source is declared down. Any other answer proves the server is alive."""
    import threading

    result = []

    def work():
        result.append(_probe_once(url, opener, timeout))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(deadline)
    return result[0] if result else (None, "no answer within %d s" % deadline)


def _probe_once(url, opener, timeout):
    opener = opener or urllib.request.build_opener()
    answer = _probe_request(url, opener, timeout, "HEAD", {})
    if answer[0] is False:
        answer = _probe_request(url, opener, timeout, "GET", {"Range": "bytes=0-0"})
    return answer


def _probe_request(url, opener, timeout, method, extra):
    request = urllib.request.Request(url, method=method, headers=dict(extra, **{"User-Agent": USER_AGENT}))
    try:
        with opener.open(request, timeout=timeout):
            return True, ""
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (404, 410) or (e.code >= 500 and e.code != 501):
            return False, "HTTP %d %s" % (e.code, e.reason)
        return True, ""          # 401/403/405/501...: the server is there, only HEAD or anonymous access is refused
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, TimeoutError) or "timed out" in str(reason):
            return None, "no answer within %d s" % timeout
        return False, "Network error: %s" % reason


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
