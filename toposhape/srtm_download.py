# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Downloads SRTM tiles (no Qt: usable from a QgsTask thread and from the tests).

Two sources are offered:

* ``nasa``: NASA SRTMGL1 v3 (1 arc-second, 30 m) from the LP DAAC cloud archive, the same files as
  https://dwtkns.com/srtm30m/. NASA requires a free Earthdata account: the user supplies an Earthdata *token*
  (revocable, preferable to a password). The token is only ever sent to Earthdata hosts, never to the storage
  servers a download is redirected to.
* ``aws``: AWS Open Data "Terrain Tiles" (Skadi), 1° tiles at 1 arc-second built from SRTM and other sources;
  public, no account.

Each tile is saved as ``<tile>.hgt`` (what GDAL reads as SRTMHGT) in the folder chosen by the user."""

import gzip
import os
import shutil
import urllib.error
import urllib.parse
import urllib.request
import zipfile

USER_AGENT = "TopoShape-QGIS"
CHUNK = 256 * 1024
HGT_SIZES = (3601 * 3601 * 2, 1201 * 1201 * 2)   # 1 arc-second and 3 arc-second tiles
MAX_REDIRECTS = 8


class DownloadError(Exception):
    """A tile could not be downloaded (message meant for the user)."""


class Cancelled(Exception):
    """The user cancelled the download."""


SOURCES = {
    "nasa": {
        "label": "NASA SRTM 1″ (Earthdata token required)",
        "url": ("https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/SRTMGL1.003/"
                "{name}.SRTMGL1.hgt/{name}.SRTMGL1.hgt.zip"),
        "archive": "zip",
        "needs_token": True,
        "auth_hosts": ("earthdata.nasa.gov",),
    },
    "aws": {
        "label": "AWS Terrain Tiles 1″ (no account)",
        "url": "https://elevation-tiles-prod.s3.amazonaws.com/skadi/{ns}/{name}.hgt.gz",
        "archive": "gz",
        "needs_token": False,
        "auth_hosts": (),
    },
}


def tile_url(source, name):
    return SOURCES[source]["url"].format(name=name, ns=name[:3])


def _host_matches(host, suffixes):
    host = (host or "").lower()
    return any(host == s or host.endswith("." + s) for s in suffixes)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects are followed by hand so the token is never forwarded to a host that is not an Earthdata host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener():
    return urllib.request.build_opener(_NoRedirect())


def fetch(url, dest, token="", auth_hosts=(), progress=None, cancelled=None, opener=None, timeout=60):
    """Saves ``url`` to the file ``dest`` (written as ``dest.part`` then renamed). ``progress(done, total)`` and
    ``cancelled()`` are optional callbacks. Returns the number of bytes written."""
    opener = opener or _opener()
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        headers = {"User-Agent": USER_AGENT}
        host = urllib.parse.urlparse(current).hostname
        if token and _host_matches(host, auth_hosts):
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(current, headers=headers)
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as e:
            location = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and location:
                current = urllib.parse.urljoin(current, location)
                e.close()
                continue
            e.close()
            if e.code in (401, 403):
                raise DownloadError("Access refused (%d): check the Earthdata token." % e.code)
            if e.code == 404:
                raise DownloadError("This tile is not available on the server (404).")
            raise DownloadError("The server answered %d %s." % (e.code, e.reason))
        except (urllib.error.URLError, OSError) as e:
            raise DownloadError("Network error: %s" % getattr(e, "reason", e))
        break
    else:
        raise DownloadError("Too many redirections.")

    part = dest + ".part"
    written = 0
    try:
        with response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            ctype = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                raise DownloadError("The server returned a web page instead of the tile (login required?).")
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


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def extract_hgt(archive, kind, name, dest_dir):
    """Unpacks the downloaded archive into ``<dest_dir>/<name>.hgt`` and checks its size."""
    target = os.path.join(dest_dir, name + ".hgt")
    part = target + ".part"
    try:
        if kind == "zip":
            with zipfile.ZipFile(archive) as z:
                members = [m for m in z.namelist() if m.lower().endswith(".hgt")]
                if not members:
                    raise DownloadError("The archive does not contain a .hgt file.")
                with z.open(members[0]) as src, open(part, "wb") as out:
                    shutil.copyfileobj(src, out, CHUNK)
        else:
            with gzip.open(archive, "rb") as src, open(part, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK)
        if os.path.getsize(part) not in HGT_SIZES:
            raise DownloadError("The extracted file has an unexpected size.")
        os.replace(part, target)
    except (zipfile.BadZipFile, EOFError, OSError, gzip.BadGzipFile) as e:
        _remove(part)
        raise DownloadError("Unreadable archive: %s" % e)
    except BaseException:
        _remove(part)
        raise
    return target


def download_tile(source, name, dest_dir, token="", progress=None, cancelled=None, skip_existing=True, opener=None):
    """Downloads one tile into ``dest_dir`` and returns the path of the ``.hgt`` file (None is never returned;
    errors raise DownloadError, a cancellation raises Cancelled)."""
    spec = SOURCES[source]
    target = os.path.join(dest_dir, name + ".hgt")
    if skip_existing and os.path.isfile(target) and os.path.getsize(target) in HGT_SIZES:
        return target
    if spec["needs_token"] and not token:
        raise DownloadError("An Earthdata token is required for this source.")
    os.makedirs(dest_dir, exist_ok=True)
    archive = os.path.join(dest_dir, name + (".hgt.zip" if spec["archive"] == "zip" else ".hgt.gz"))
    fetch(tile_url(source, name), archive, token, spec["auth_hosts"], progress, cancelled, opener)
    try:
        return extract_hgt(archive, spec["archive"], name, dest_dir)
    finally:
        _remove(archive)
