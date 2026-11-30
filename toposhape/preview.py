# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Apercu en temps reel : recalcul du relief sur la zone visible a chaque changement de reglage."""

import math
import os
import tempfile

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMessageLog, QgsProject, QgsRasterLayer, QgsTask,
)
from qgis.PyQt.QtCore import QObject, QTimer

from . import core
from .i18n import tr
from .algorithm import apply_gray_style
from .legend import apply_legend
from .runner import _can_cancel, temp_root

DEBOUNCE_MS = 150
MAX_PX = 600000  # pixels calcules par apercu (au-dela : sous-echantillonnage)


class PreviewTask(QgsTask):
    def __init__(self, src, dst, params, win, zrange):
        super().__init__("TopoShape: preview", _can_cancel())
        self.src, self.dst, self.params, self.win, self.zrange = src, dst, params, win, zrange
        self.written = False
        self.error = None

    def run(self):
        try:
            if self.params.mode == "couleur" and not self.params.palette_stops and self.zrange is None and (
                    self.params.zmin is None or self.params.zmax is None):
                from osgeo import gdal
                ds = gdal.Open(self.src)
                b = ds.GetRasterBand(int(self.params.band))
                self.zrange = core.auto_z_range(b, ds.RasterXSize, ds.RasterYSize, b.GetNoDataValue())
            self.written = core.render_window(self.src, self.dst, self.params, self.win, MAX_PX, self.zrange)
            return True
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False


class LivePreview(QObject):
    def __init__(self, iface, dialog):
        super().__init__(dialog)
        self.iface, self.dialog = iface, dialog
        self.canvas = iface.mapCanvas()
        self.src = None
        self.gt = self.srs = None
        self.size = (0, 0)
        self.zrange = None
        self.layer = None
        self.task = None
        self.dirty = False
        self.counter = 0
        self.files = []
        self.active = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._start)
        folder = os.path.join(temp_root(), "toposhape", "preview_%d" % os.getpid())
        os.makedirs(folder, exist_ok=True)
        self.folder = folder

    # ------------------------------------------------------------ cycle de vie
    def start(self, src_path, name):
        """Active l'apercu pour ce MNT (nom = nom de la couche d'apercu)."""
        if self.src != src_path:
            self.zrange = None
            self.gt, wkt, W, H = core.source_info(src_path)
            self.srs = QgsCoordinateReferenceSystem.fromWkt(wkt)
            self.size = (W, H)
            self.src = src_path
        self.name = name
        if not self.active:
            self.active = True
            self.canvas.extentsChanged.connect(self.request)
            QgsProject.instance().layerWillBeRemoved.connect(self._layer_removed)
        self._set_visible(True)
        self.request()

    def stop(self):
        if self.active:
            self.active = False
            try:
                self.canvas.extentsChanged.disconnect(self.request)
                QgsProject.instance().layerWillBeRemoved.disconnect(self._layer_removed)
            except (TypeError, RuntimeError):
                pass
        self.timer.stop()
        self.dirty = False
        self.src = None
        if self.task is not None:
            self.task.cancel()
        self._set_visible(False)   # la couche d'apercu reste dans le projet, simplement desactivee

    def remove(self):
        """Arret definitif : retire la couche d'apercu du projet et supprime les fichiers temporaires."""
        self.stop()
        if self.layer is not None:
            try:
                QgsProject.instance().removeMapLayer(self.layer.id())
            except RuntimeError:
                pass
            self.layer = None
        self._cleanup(keep=None)

    def _set_visible(self, visible):
        if self.layer is None:
            return
        node = QgsProject.instance().layerTreeRoot().findLayer(self.layer.id())
        if node is not None:
            node.setItemVisibilityChecked(visible)

    def _layer_removed(self, layer_id):
        if self.layer is not None and self.layer.id() == layer_id:
            self.layer = None

    # ---------------------------------------------------------------- calcul
    def request(self, *_):
        if self.active and self.src:
            self.timer.start(DEBOUNCE_MS)

    def _window(self):
        """Etendue visible du canevas -> fenetre en pixels du MNT (ou None)."""
        ext = self.canvas.extent()
        dest = self.canvas.mapSettings().destinationCrs()
        if self.srs.isValid() and dest.isValid() and dest != self.srs:
            try:
                ext = QgsCoordinateTransform(dest, self.srs, QgsProject.instance()).transformBoundingBox(ext)
            except Exception:  # noqa: BLE001
                return None
        gt = self.gt
        xa, xb = (ext.xMinimum() - gt[0]) / gt[1], (ext.xMaximum() - gt[0]) / gt[1]
        ya, yb = (ext.yMaximum() - gt[3]) / gt[5], (ext.yMinimum() - gt[3]) / gt[5]
        x0, x1 = max(0, math.floor(min(xa, xb))), min(self.size[0], math.ceil(max(xa, xb)))
        y0, y1 = max(0, math.floor(min(ya, yb))), min(self.size[1], math.ceil(max(ya, yb)))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None
        return x0, y0, x1 - x0, y1 - y0

    def _start(self):
        if not (self.active and self.src):
            return
        if self.task is not None:
            self.dirty = True
            return
        win = self._window()
        if win is None:
            return
        self.counter += 1
        dst = os.path.join(self.folder, "preview_%d.tif" % self.counter)
        task = PreviewTask(self.src, dst, self.dialog.build_params(), win, self.zrange)
        task.taskCompleted.connect(lambda t=task: self._done(t))
        task.taskTerminated.connect(lambda t=task: self._failed(t))
        self.task = task
        from qgis.core import QgsApplication
        QgsApplication.taskManager().addTask(task)

    def _failed(self, task):
        if task.error:
            QgsMessageLog.logMessage("Preview: %s" % task.error, "TopoShape")
        self.task = None
        if self.dirty and self.active:
            self.dirty = False
            self.request()

    def _done(self, task):
        self.task = None
        if not self.active:
            return
        self.zrange = task.zrange or self.zrange
        if task.written:
            self._show(task.dst, task.params)
        if self.dirty:
            self.dirty = False
            self.request()

    # --------------------------------------------------------------- affichage
    def _show(self, path, params=None):
        name = "%s %s" % (self.name, tr("(preview)"))
        self.files.append(path)
        if self.layer is None:
            layer = QgsRasterLayer(path, name)
            if not layer.isValid():
                return
            self.layer = layer
            project = QgsProject.instance()
            project.addMapLayer(layer, False)
            project.layerTreeRoot().insertLayer(0, layer)
        else:
            self.layer.setDataSource(path, name, "gdal")
        apply_gray_style(self.layer)
        if params is not None:
            apply_legend(self.layer, params)
        self.layer.triggerRepaint()
        self._cleanup(keep=path)

    def _cleanup(self, keep):
        for f in list(self.files):
            if f != keep:
                try:
                    os.remove(f)
                    self.files.remove(f)
                except OSError:
                    pass  # fichier encore verrouille par QGIS : sera retente
