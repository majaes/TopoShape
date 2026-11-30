# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Calcul en arriere-plan (QgsTask) puis ajout de la couche dans le projet."""

import os
import tempfile
import time

from qgis.core import Qgis, QgsApplication, QgsProject, QgsRasterLayer, QgsTask
from qgis.PyQt.QtCore import QStandardPaths

from . import core
from .i18n import tr
from .algorithm import apply_gray_style
from .legend import apply_legend

_tasks = []  # references pour eviter le ramasse-miettes


def temp_root():
    """Dossier temporaire tel que QGIS le reconnait (forme longue, barres obliques) : les couches
    qui y sont stockees recoivent l'indicateur « couche temporaire » (QgsMapLayer.isTemporary)."""
    try:
        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
    except AttributeError:
        loc = QStandardPaths.writableLocation(QStandardPaths.TempLocation)
    return loc or tempfile.gettempdir()


def _level(name):
    try:
        return getattr(Qgis.MessageLevel, name)
    except AttributeError:
        return getattr(Qgis, name)


def _can_cancel():
    try:
        return QgsTask.Flag.CanCancel
    except AttributeError:
        return QgsTask.CanCancel


class ReliefTask(QgsTask):
    def __init__(self, src, params, dst, layer_name):
        super().__init__(tr("TopoShape: %s") % layer_name, _can_cancel())
        self.src, self.params, self.dst, self.layer_name = src, params, dst, layer_name
        self.error = None

    # QgsTask fournit deja isCanceled() et setProgress(), utilises par core.run
    def run(self):
        try:
            return bool(core.run(self.src, self.dst, self.params, self))
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False


def start_relief_task(iface, src, params, dst, layer_name, load=True, on_progress=None, on_done=None):
    """params : core.ReliefParams. dst=None : fichier temporaire (dossier temporaire du systeme).
    on_done(ok, message) est appele a la fin."""
    temporary = dst is None
    if temporary:
        folder = os.path.join(temp_root(), "toposhape")
        os.makedirs(folder, exist_ok=True)
        dst = os.path.join(folder, "relief_%d_%d.tif" % (os.getpid(), int(time.time() * 1000)))
    task = ReliefTask(src, params, dst, layer_name)

    def done(ok, text, level, duration=6):
        iface.messageBar().pushMessage("TopoShape", text, level=_level(level), duration=duration)
        if task in _tasks:
            _tasks.remove(task)
        if on_done:
            on_done(ok, text)

    def finished_ok():
        if not load:
            done(True, tr("Done: %s") % dst, "Success")
            return
        layer = QgsRasterLayer(dst, layer_name)
        if layer.isValid():
            apply_gray_style(layer)
            apply_legend(layer, params)
            QgsProject.instance().addMapLayer(layer)
            done(True, tr("Layer “%s” added%s.") % (layer_name, tr(" (temporary)") if temporary else ""), "Success")
        else:
            done(False, tr("Output layer unreadable: %s") % dst, "Critical")

    def finished_fail():
        if task.error:
            done(False, tr("Failed: %s") % task.error, "Critical", 0)
        else:
            done(False, tr("Cancelled."), "Warning", 4)

    task.taskCompleted.connect(finished_ok)
    task.taskTerminated.connect(finished_fail)
    if on_progress:
        task.progressChanged.connect(on_progress)
    _tasks.append(task)
    QgsApplication.taskManager().addTask(task)
    return task
