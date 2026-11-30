# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Calcul en arriere-plan (QgsTask) puis ajout de la couche dans le projet."""

import os
import tempfile
import time

from qgis.core import Qgis, QgsApplication, QgsProject, QgsRasterLayer, QgsTask

from . import core
from .algorithm import apply_gray_style

_tasks = []  # references pour eviter le ramasse-miettes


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
        super().__init__("TopoShape : %s" % layer_name, _can_cancel())
        self.src, self.params, self.dst, self.layer_name = src, params, dst, layer_name
        self.error = None

    # QgsTask fournit deja isCanceled() et setProgress(), utilises par core.run
    def run(self):
        try:
            return bool(core.run(self.src, self.dst, self.params, self))
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False


def start_relief_task(iface, src, level, dst, layer_name, on_done=None):
    """dst=None : couche temporaire (fichier dans le dossier temporaire du systeme)."""
    temporary = dst is None
    if temporary:
        folder = os.path.join(tempfile.gettempdir(), "toposhape")
        os.makedirs(folder, exist_ok=True)
        dst = os.path.join(folder, "relief_%d.tif" % int(time.time() * 1000))
    task = ReliefTask(src, core.params_for_level(level), dst, layer_name)

    def finished_ok():
        layer = QgsRasterLayer(dst, layer_name)
        if layer.isValid():
            apply_gray_style(layer)
            QgsProject.instance().addMapLayer(layer)
            iface.messageBar().pushMessage(
                "TopoShape", "Couche « %s » ajoutée%s." % (layer_name, " (temporaire)" if temporary else ""),
                level=_level("Success"), duration=6)
        else:
            iface.messageBar().pushMessage("TopoShape", "Couche produite illisible : %s" % dst,
                                           level=_level("Critical"))
        _cleanup(task)
        if on_done:
            on_done(True)

    def finished_fail():
        if task.error:
            iface.messageBar().pushMessage("TopoShape", "Échec : %s" % task.error, level=_level("Critical"))
        else:
            iface.messageBar().pushMessage("TopoShape", "Traitement annulé.", level=_level("Warning"), duration=4)
        _cleanup(task)
        if on_done:
            on_done(False)

    task.taskCompleted.connect(finished_ok)
    task.taskTerminated.connect(finished_fail)
    _tasks.append(task)
    QgsApplication.taskManager().addTask(task)
    iface.messageBar().pushMessage("TopoShape", "Calcul du relief en cours (progression en bas à droite)…",
                                   level=_level("Info"), duration=4)
    return task


def _cleanup(task):
    if task in _tasks:
        _tasks.remove(task)
