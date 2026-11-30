# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Cleanup of the plugin's temporary folder (<TEMP>/toposhape).

Temporary layers (preview and outputs without a path) are heavy GeoTIFF files. They are deleted:
  - when QGIS exits and when the plugin is deactivated or uninstalled (this session's files);
  - at startup, for leftovers of earlier sessions (finished processes, crashes, older versions) - never the files of
    the running process, which may already be in use by a freshly opened panel.
Files of another running QGIS instance are never touched: names carry the process id (preview_<pid>,
relief_<pid>_<timestamp>.tif) and locked files are skipped.
"""

import os
import re
import shutil
import sys

from qgis.core import QgsProject

from . import log
from .runner import temp_root

_RE_PREVIEW = re.compile(r"^preview_(\d+)$")
_RE_RELIEF = re.compile(r"^relief_(?:(\d+)_)?\d+\.tif")   # relief_<pid>_<ms>.tif (older format: relief_<ms>.tif)
_ERROR_ACCESS_DENIED = 5
_STILL_ACTIVE = 259


def folder():
    return os.path.join(temp_root(), "toposhape")


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def pid_alive(pid):
    """True when a process with this id is running. A process we are not allowed to query (access denied, e.g. an
    elevated QGIS of the same user) counts as alive: its files must not be deleted."""
    if pid == os.getpid():
        return True
    if sys.platform.startswith("win"):
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return bool(ok) and code.value == _STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def release_project_layers():
    """Removes from the project the layers stored in the plugin's temporary folder (they would be invalid once the
    files are deleted); this also releases the file locks."""
    root = _norm(folder()) + os.sep
    ids = []
    for lyr in QgsProject.instance().mapLayers().values():
        try:
            src = _norm(lyr.source().split("|")[0])
        except (TypeError, ValueError, OSError):
            continue
        if src.startswith(root):
            ids.append(lyr.id())
    if ids:
        QgsProject.instance().removeMapLayers(ids)
    return len(ids)


def cleanup(own_only=False, include_own=True):
    """Deletes temporary files of this session (include_own) and of finished sessions (unless own_only).
    Locked files are skipped. Returns (number of items removed, bytes freed)."""
    root = folder()
    if not os.path.isdir(root):
        return 0, 0
    me = os.getpid()
    removed = freed = 0
    for name in os.listdir(root):
        path = os.path.join(root, name)
        m_prev, m_rel = _RE_PREVIEW.match(name), _RE_RELIEF.match(name)
        if m_prev:
            pid = int(m_prev.group(1))
        elif m_rel:
            pid = int(m_rel.group(1)) if m_rel.group(1) else None   # None: file of an older plugin version
        else:
            continue                                                # foreign file: never touched
        mine = pid == me
        if mine and not include_own:
            continue
        if not (mine or (not own_only and (pid is None or not pid_alive(pid)))):
            continue
        try:
            if os.path.isdir(path):
                size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)
                shutil.rmtree(path)
            else:
                size = os.path.getsize(path)
                os.remove(path)
            removed += 1
            freed += size
        except OSError as e:
            log.info("Temporary item kept (locked or already removed): %s (%s)" % (name, e))
    try:
        os.rmdir(root)   # succeeds only when the folder is empty
    except OSError:
        pass             # not empty: foreign or locked files remain, nothing to do
    return removed, freed
