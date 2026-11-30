# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Live preview: the relief is recomputed on the visible map area whenever a setting changes."""

import math
import os

from qgis.core import (
    QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject, QgsRasterLayer, QgsTask,
)
from qgis.PyQt.QtCore import QObject, QTimer

from . import core, log
from .algorithm import apply_gray_style
from .i18n import tr
from .legend import apply_legend
from .runner import _can_cancel, temp_root

DEBOUNCE_MS = 150
MAX_PX = 600000  # pixels computed per preview (larger windows are subsampled)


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
                self.zrange = core.source_zrange(self.src, self.params.band)
            self.written = core.render_window(self.src, self.dst, self.params, self.win, MAX_PX, self.zrange)
            return True
        except Exception as e:  # noqa: BLE001  (any failure must end the task cleanly; it is reported in the log)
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
        self.name = "relief"
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._start)
        self.folder = os.path.join(temp_root(), "toposhape", "preview_%d" % os.getpid())
        os.makedirs(self.folder, exist_ok=True)

    # ------------------------------------------------------------ life cycle
    def start(self, src_path, name):
        """Activates the preview for this DEM (name = name of the preview layer)."""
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
                pass   # already disconnected (the canvas or the project is being destroyed)
        self.timer.stop()
        self.dirty = False
        self.src = None
        if self.task is not None:
            self.task.cancel()
        self._set_visible(False)   # the preview layer stays in the project, simply deactivated

    def remove(self):
        """Final stop: removes the preview layer from the project and deletes the temporary files."""
        self.stop()
        if self.layer is not None:
            try:
                QgsProject.instance().removeMapLayer(self.layer.id())
            except RuntimeError:
                pass   # the layer object is already gone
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

    # ---------------------------------------------------------------- computation
    def request(self, *_):
        if self.active and self.src:
            self.timer.start(DEBOUNCE_MS)

    def _window(self):
        """Visible canvas extent -> window in DEM pixels (or None)."""
        ext = self.canvas.extent()
        dest = self.canvas.mapSettings().destinationCrs()
        if self.srs.isValid() and dest.isValid() and dest != self.srs:
            try:
                ext = QgsCoordinateTransform(dest, self.srs, QgsProject.instance()).transformBoundingBox(ext)
            except Exception as e:  # noqa: BLE001  (QgsCsException: no valid transformation)
                log.warning("Preview: cannot transform the map extent (%s)" % e)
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
        os.makedirs(self.folder, exist_ok=True)   # the folder may have been cleaned meanwhile
        self.counter += 1
        dst = os.path.join(self.folder, "preview_%d.tif" % self.counter)
        task = PreviewTask(self.src, dst, self.dialog.build_params(), win, self.zrange)
        task.taskCompleted.connect(lambda t=task: self._done(t))
        task.taskTerminated.connect(lambda t=task: self._failed(t))
        self.task = task
        QgsApplication.taskManager().addTask(task)

    def _failed(self, task):
        if task.error:
            log.warning("Preview: %s" % task.error)
        self.task = None
        if self.dirty and self.active:
            self.dirty = False
            self.request()

    def _done(self, task):
        self.task = None
        if not self.active:
            return
        if task.error:   # run() reports a handled failure as a completed task: show it in the log
            log.warning("Preview: %s" % task.error)
        self.zrange = task.zrange or self.zrange
        if task.written:
            self._show(task.dst, task.params)
        if self.dirty:
            self.dirty = False
            self.request()

    # --------------------------------------------------------------- display
    def _show(self, path, params=None):
        name = "%s %s" % (self.name, tr("(preview)"))
        self.files.append(path)
        if self.layer is None:
            layer = QgsRasterLayer(path, name)
            if not layer.isValid():
                log.warning("Preview: the computed image cannot be read (%s)" % path)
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
                except OSError as e:
                    log.info("Preview file kept for now (locked by QGIS): %s (%s)" % (f, e))
