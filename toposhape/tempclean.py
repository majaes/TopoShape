# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Nettoyage du dossier temporaire du plugin (<TEMP>/toposhape).

Les couches temporaires (aperçu et sortie sans chemin) sont des fichiers GeoTIFF lourds. Ils sont supprimés :
  - à la fermeture de QGIS et à la désactivation / suppression du plugin (fichiers de cette session) ;
  - au démarrage, pour les restes d'anciennes sessions (processus terminés, plantages, anciennes versions).
Les fichiers d'une autre instance de QGIS encore ouverte ne sont jamais touchés : les noms portent le numéro
de processus (preview_<pid>, relief_<pid>_<horodatage>.tif) et les fichiers verrouillés sont ignorés."""

import os
import re
import shutil
import sys

from qgis.core import QgsProject

from .runner import temp_root

_RE_PREVIEW = re.compile(r"^preview_(\d+)$")
_RE_RELIEF = re.compile(r"^relief_(?:(\d+)_)?\d+\.tif")   # relief_<pid>_<ms>.tif (ancien format : relief_<ms>.tif)


def folder():
    return os.path.join(temp_root(), "toposhape")


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def _pid_alive(pid):
    if pid == os.getpid():
        return True
    if sys.platform.startswith("win"):
        import ctypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def release_project_layers():
    """Retire du projet les couches dont la source est dans le dossier temporaire du plugin
    (elles seraient invalides apres suppression) : libere aussi les verrous de fichiers."""
    root = _norm(folder()) + os.sep
    ids = []
    for lyr in QgsProject.instance().mapLayers().values():
        try:
            src = _norm(lyr.source().split("|")[0])
        except Exception:  # noqa: BLE001
            continue
        if src.startswith(root):
            ids.append(lyr.id())
    if ids:
        QgsProject.instance().removeMapLayers(ids)
    return len(ids)


def cleanup(own_only=False):
    """Supprime les fichiers temporaires de cette session et ceux des sessions terminees.
    Retourne (nombre d'elements supprimes, octets liberes). Les fichiers verrouilles sont ignores."""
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
            pid = int(m_rel.group(1)) if m_rel.group(1) else None   # None : fichier d'une ancienne version
        else:
            continue                                                # fichier etranger : on n'y touche pas
        mine = pid == me
        if not (mine or (not own_only and (pid is None or not _pid_alive(pid)))):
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
        except OSError:
            pass   # verrouille ou deja supprime : sera retente a la prochaine occasion
    try:
        os.rmdir(root)   # ne reussit que si le dossier est vide
    except OSError:
        pass
    return removed, freed
