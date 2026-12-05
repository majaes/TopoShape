# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""“Download” tab: pick SRTM tiles on the QGIS map canvas (1° grid, like https://dwtkns.com/srtm30m/) and download
them into a folder chosen by the user."""

import os

import numpy as np
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject, QgsRasterLayer,
    QgsRectangle, QgsSettings, QgsTask,
)
from qgis.gui import QgsFileWidget, QgsMapCanvasItem, QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QColor, QDesktopServices, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from . import log, srtm_download, srtm_tiles
from .i18n import tr

WGS84 = "EPSG:4326"
MEBIBYTE = 1024 * 1024
TILE_ESTIMATE_MB = 20          # a zipped / gzipped 1° tile weighs roughly 10-25 MB
TOKEN_URL = "https://urs.earthdata.nasa.gov/profile"
ACCOUNT_URL = "https://urs.earthdata.nasa.gov/users/new"
SETTINGS_FOLDER = "TopoShape/downloadFolder"
SETTINGS_SOURCE = "TopoShape/downloadSource"
MAX_SLOW_TILES = 1500          # grids in a CRS other than EPSG:4326 / 3857 are drawn tile by tile
_tasks = []                    # keeps the running download tasks alive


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


def _index_arrays():
    """(south, west) of every existing tile as two integer arrays (built once)."""
    global _ARRAYS
    if _ARRAYS is None:
        corners = [srtm_tiles.parse_tile(n) for n in sorted(srtm_tiles.load_index())]
        arr = np.array(corners, dtype=np.int32).reshape(-1, 2)
        _ARRAYS = (arr[:, 0], arr[:, 1])
    return _ARRAYS


_ARRAYS = None


def _merc_x(lon):
    return np.asarray(lon, dtype=np.float64) * 20037508.342789244 / 180.0


def _merc_y(lat):
    lat = np.clip(np.asarray(lat, dtype=np.float64), -85.0511287798, 85.0511287798)
    return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * 6378137.0


def _unmerc_y(y):
    return np.degrees(2 * np.arctan(np.exp(np.asarray(y, dtype=np.float64) / 6378137.0)) - np.pi / 2)


class TileGridItem(QgsMapCanvasItem):
    """Draws the 1° SRTM tiles over the map canvas: existing tiles in yellow, selected ones in orange."""

    def __init__(self, canvas, page):
        super().__init__(canvas)
        self._canvas, self._page = canvas, page
        self.setZValue(60)

    def boundingRect(self):
        return QRectF(0, 0, self._canvas.width(), self._canvas.height())

    def paint(self, painter, *args):
        try:
            self._paint(painter)
        except Exception as e:  # noqa: BLE001  (a drawing problem must never break the map canvas)
            log.warning("Tile grid not drawn: %s" % e)

    # ---------------------------------------------------------------- geometry helpers
    def _kind(self, settings):
        authid = settings.destinationCrs().authid()
        if abs(settings.rotation()) > 1e-9:
            return None
        return {"EPSG:4326": "geo", "EPSG:3857": "merc"}.get(authid)

    def _visible_wgs84(self, settings, kind):
        ext = settings.visibleExtent()
        if kind == "geo":
            return ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum()
        if kind == "merc":
            return (ext.xMinimum() * 180.0 / 20037508.342789244, float(_unmerc_y(ext.yMinimum())),
                    ext.xMaximum() * 180.0 / 20037508.342789244, float(_unmerc_y(ext.yMaximum())))
        to_wgs = QgsCoordinateTransform(settings.destinationCrs(), QgsCoordinateReferenceSystem(WGS84),
                                        QgsProject.instance())
        box = to_wgs.transformBoundingBox(ext)
        return box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()

    def _paint(self, painter):
        settings = self._canvas.mapSettings()
        kind = self._kind(settings)
        try:
            west, south, east, north = self._visible_wgs84(settings, kind)
        except Exception:  # noqa: BLE001  (extent not transformable, e.g. a local projection far from the data)
            return
        souths, wests = _index_arrays()
        keep = (wests + 1 > west) & (wests < east) & (souths + 1 > south) & (souths < north)
        s, w = souths[keep], wests[keep]
        if not len(s):
            return
        selected = {srtm_tiles.parse_tile(n) for n in self._page.selected}
        painter.setRenderHint(painter.RenderHint.Antialiasing, False)
        pen = QPen(QColor(150, 120, 20, 150))
        pen.setWidth(0)
        painter.setPen(pen)
        ext = settings.visibleExtent()
        mupp = settings.mapUnitsPerPixel()
        if kind:
            x0 = _merc_x(w) if kind == "merc" else w.astype(np.float64)
            x1 = _merc_x(w + 1) if kind == "merc" else (w + 1).astype(np.float64)
            y0 = _merc_y(s) if kind == "merc" else s.astype(np.float64)
            y1 = _merc_y(s + 1) if kind == "merc" else (s + 1).astype(np.float64)
            px0, px1 = (x0 - ext.xMinimum()) / mupp, (x1 - ext.xMinimum()) / mupp
            py0, py1 = (ext.yMaximum() - y1) / mupp, (ext.yMaximum() - y0) / mupp
            rects = [QRectF(a, b, c - a, d - b) for a, b, c, d in zip(px0, py0, px1, py1)]
            chosen = np.array([(int(a), int(b)) in selected for a, b in zip(s, w)], dtype=bool)
            painter.setBrush(QColor(255, 220, 90, 70))
            painter.drawRects([r for r, c in zip(rects, chosen) if not c])
            painter.setBrush(QColor(255, 120, 0, 150))
            painter.drawRects([r for r, c in zip(rects, chosen) if c])
            if len(rects) <= 60 and px1[0] - px0[0] > 60:
                self._labels(painter, rects, s, w)
        elif len(s) <= MAX_SLOW_TILES:
            to_map = QgsCoordinateTransform(QgsCoordinateReferenceSystem(WGS84), settings.destinationCrs(),
                                            QgsProject.instance())
            to_pixel = settings.mapToPixel()
            for a, b in zip(s, w):
                poly = QPolygonF()
                try:
                    for lon, lat in ((b, a), (b + 1, a), (b + 1, a + 1), (b, a + 1)):
                        p = to_pixel.transform(to_map.transform(QgsPointXY(float(lon), float(lat))))
                        poly.append(QPointF(p.x(), p.y()))
                except Exception:  # noqa: BLE001  (a corner outside the projection's domain)
                    continue
                painter.setBrush(QColor(255, 120, 0, 150) if (int(a), int(b)) in selected
                                 else QColor(255, 220, 90, 70))
                painter.drawPolygon(poly)

    def _labels(self, painter, rects, s, w):
        painter.setPen(QColor(90, 70, 10))
        for r, a, b in zip(rects, s, w):
            painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter), srtm_tiles.tile_name(int(a), int(b)))


class TilePickTool(QgsMapTool):
    """Click a tile to select / unselect it; drag a rectangle to select every tile inside (Ctrl: unselect)."""

    def __init__(self, canvas, page):
        super().__init__(canvas)
        self._canvas, self._page = canvas, page
        self._press = None
        self._band = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _new_band(self):
        self._band = QgsRubberBand(self._canvas, Qgis.GeometryType.Polygon)
        self._band.setColor(QColor(255, 120, 0, 200))
        self._band.setFillColor(QColor(255, 120, 0, 50))
        self._band.setWidth(2)

    def _clear_band(self):
        if self._band is not None:
            self._band.reset(Qgis.GeometryType.Polygon)
            self._canvas.scene().removeItem(self._band)
            self._band = None

    def canvasPressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = (event.pos(), event.mapPoint())

    def canvasMoveEvent(self, event):
        if self._press is None:
            return
        if (event.pos() - self._press[0]).manhattanLength() < 5:
            return
        if self._band is None:
            self._new_band()
        a, b = self._press[1], event.mapPoint()
        self._band.reset(Qgis.GeometryType.Polygon)
        for x, y in ((a.x(), a.y()), (b.x(), a.y()), (b.x(), b.y()), (a.x(), b.y())):
            self._band.addPoint(QgsPointXY(x, y), False)
        self._band.closePoints()

    def canvasReleaseEvent(self, event):
        if self._press is None or event.button() != Qt.MouseButton.LeftButton:
            return
        start_px, start_pt = self._press
        self._press = None
        dragged = (event.pos() - start_px).manhattanLength() >= 5
        self._clear_band()
        if dragged:
            rect = QgsRectangle(start_pt, event.mapPoint())
            remove = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._page.select_rectangle(rect, remove)
        else:
            self._page.toggle_point(event.mapPoint())

    def deactivate(self):
        self._press = None
        self._clear_band()
        super().deactivate()


class DownloadTask(QgsTask):
    """Downloads the selected tiles one after the other, in the background."""

    tile_done = pyqtSignal(str, bool, str)     # tile name, success, message (emitted from the worker thread)

    def __init__(self, source, names, folder, token, skip_existing):
        super().__init__(tr("TopoShape: download SRTM tiles"), _can_cancel())
        self.source, self.names, self.folder = source, names, folder
        self.token, self.skip_existing = token, skip_existing
        self.paths = []
        self.failed = []
        self.cancelled = False

    def run(self):
        total = len(self.names)
        for i, name in enumerate(self.names):
            if self.isCanceled():
                self.cancelled = True
                return False

            def progress(done, size, i=i):
                share = (done / size) if size else 0.0
                self.setProgress(100.0 * (i + min(share, 1.0)) / total)

            try:
                path = srtm_download.download_tile(self.source, name, self.folder, self.token, progress,
                                                   self.isCanceled, self.skip_existing)
                self.paths.append(path)
                self.tile_done.emit(name, True, path)
            except srtm_download.Cancelled:
                self.cancelled = True
                return False
            except srtm_download.DownloadError as e:
                self.failed.append(name)
                self.tile_done.emit(name, False, str(e))
            except Exception as e:  # noqa: BLE001  (never let one tile stop the others silently)
                self.failed.append(name)
                self.tile_done.emit(name, False, "%s: %s" % (type(e).__name__, e))
            self.setProgress(100.0 * (i + 1) / total)
        return True


class DownloadPage(QWidget):
    """The “Download” tab."""

    changed = pyqtSignal()

    def __init__(self, iface, log_callback, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._log = log_callback
        self.selected = []
        self._tr_items = []
        self._token = ""
        self._grid = None
        self._tool = None
        self._previous_tool = None
        self._active = False
        self._task = None
        self._build()
        self.retranslate()

    # ------------------------------------------------------------------ i18n
    def _t(self, setter, text):
        self._tr_items.append((setter, text))
        setter(tr(text))

    def retranslate(self):
        for setter, text in self._tr_items:
            setter(tr(text))
        self.cmb_source.blockSignals(True)
        for i, key in enumerate(srtm_download.SOURCES):
            self.cmb_source.setItemText(i, tr(srtm_download.SOURCES[key]["label"]))
        self.cmb_source.blockSignals(False)
        self._update_summary()

    # ------------------------------------------------------------------ UI
    def _build(self):
        v = QVBoxLayout(self)
        self.lbl_help = QLabel()
        self.lbl_help.setWordWrap(True)
        self._t(self.lbl_help.setText,
                "Click a tile on the map to select it, drag a rectangle to select every tile inside it "
                "(Ctrl+drag unselects). Pan with the middle button or the wheel; turn the picker off to use "
                "the other map tools.")
        v.addWidget(self.lbl_help)

        self.btn_pick = QPushButton()
        self.btn_pick.setCheckable(True)
        self._t(self.btn_pick.setText, "Pick tiles on the map")
        self.btn_pick.toggled.connect(self._pick_toggled)
        v.addWidget(self.btn_pick)

        row = QHBoxLayout()
        self.ed_place = QLineEdit()
        self._t(self.ed_place.setPlaceholderText, "Go to “lat, lon” or a tile name (N45E006)…")
        self.ed_place.returnPressed.connect(self.go_to_place)
        self.btn_osm = QPushButton()
        self._t(self.btn_osm.setText, "Add a basemap")
        self._t(self.btn_osm.setToolTip, "Adds an OpenStreetMap XYZ layer under the other layers, to find your way")
        self.btn_osm.clicked.connect(self.add_basemap)
        row.addWidget(self.ed_place, 1)
        row.addWidget(self.btn_osm)
        v.addLayout(row)

        self.lbl_selection = QLabel()
        v.addWidget(self.lbl_selection)
        self.lst = QListWidget()
        self.lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.lst.setMinimumHeight(90)
        v.addWidget(self.lst, 1)
        row = QHBoxLayout()
        self.btn_remove = QPushButton()
        self._t(self.btn_remove.setText, "Remove")
        self.btn_remove.clicked.connect(self.remove_selected_items)
        self.btn_clear = QPushButton()
        self._t(self.btn_clear.setText, "Clear")
        self.btn_clear.clicked.connect(self.clear_selection)
        row.addWidget(self.btn_remove)
        row.addWidget(self.btn_clear)
        row.addStretch(1)
        v.addLayout(row)

        lbl = QLabel()
        self._t(lbl.setText, "Data source")
        v.addWidget(lbl)
        self.cmb_source = QComboBox()
        for key in srtm_download.SOURCES:
            self.cmb_source.addItem(srtm_download.SOURCES[key]["label"], key)
        saved = QgsSettings().value(SETTINGS_SOURCE, "nasa")
        self.cmb_source.setCurrentIndex(max(0, self.cmb_source.findData(saved)))
        self.cmb_source.currentIndexChanged.connect(self._source_changed)
        v.addWidget(self.cmb_source)

        self.box_token = QWidget()
        tv = QVBoxLayout(self.box_token)
        tv.setContentsMargins(0, 0, 0, 0)
        self.lbl_token = QLabel()
        self._t(self.lbl_token.setText, "NASA Earthdata token")
        tv.addWidget(self.lbl_token)
        self.ed_token = QLineEdit()
        self.ed_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._t(self.ed_token.setPlaceholderText, "Paste your Earthdata token (kept in memory only)")
        self.ed_token.textChanged.connect(self._token_changed)
        tv.addWidget(self.ed_token)
        links = QHBoxLayout()
        self.btn_account = QPushButton()
        self._t(self.btn_account.setText, "Create a free account")
        self.btn_account.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ACCOUNT_URL)))
        self.btn_get_token = QPushButton()
        self._t(self.btn_get_token.setText, "Generate a token")
        self._t(self.btn_get_token.setToolTip, "Opens your Earthdata profile: use “Generate Token” there")
        self.btn_get_token.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TOKEN_URL)))
        links.addWidget(self.btn_account)
        links.addWidget(self.btn_get_token)
        links.addStretch(1)
        tv.addLayout(links)
        v.addWidget(self.box_token)

        lbl = QLabel()
        self._t(lbl.setText, "Download folder")
        v.addWidget(lbl)
        self.folder = QgsFileWidget()
        try:
            self.folder.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        except AttributeError:
            self.folder.setStorageMode(QgsFileWidget.GetDirectory)
        self._t(self.folder.setDialogTitle, "Choose the download folder")
        self.folder.setFilePath(QgsSettings().value(SETTINGS_FOLDER, "") or "")
        self.folder.fileChanged.connect(lambda p: QgsSettings().setValue(SETTINGS_FOLDER, p))
        self.folder.fileChanged.connect(lambda _p: self._update_summary())
        v.addWidget(self.folder)

        self.chk_skip = QCheckBox()
        self._t(self.chk_skip.setText, "Skip tiles already in the folder")
        self.chk_skip.setChecked(True)
        v.addWidget(self.chk_skip)
        self.chk_add = QCheckBox()
        self._t(self.chk_add.setText, "Add the tiles to the project when done")
        self.chk_add.setChecked(True)
        v.addWidget(self.chk_add)
        self.chk_vrt = QCheckBox()
        self._t(self.chk_vrt.setText, "Combine several tiles into one virtual mosaic (.vrt)")
        self.chk_vrt.setChecked(True)
        v.addWidget(self.chk_vrt)

        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        v.addWidget(self.lbl_summary)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.btn_download = QPushButton()
        self._t(self.btn_download.setText, "Download")
        self.btn_download.clicked.connect(self.start_download)
        self.btn_cancel = QPushButton()
        self._t(self.btn_cancel.setText, "Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_download)
        row.addWidget(self.btn_download)
        row.addWidget(self.btn_cancel)
        v.addLayout(row)
        self.lbl_credit = QLabel()
        self.lbl_credit.setWordWrap(True)
        self.lbl_credit.setOpenExternalLinks(True)
        self._t(self.lbl_credit.setText,
                "Tile index and idea: <a href=\"https://dwtkns.com/srtm30m/\">dwtkns.com/srtm30m</a> (Derek "
                "Watkins). SRTM data: NASA / NGA / USGS.")
        v.addWidget(self.lbl_credit)
        self._source_changed()

    # ------------------------------------------------------------------ canvas
    @property
    def canvas(self):
        return self.iface.mapCanvas()

    def set_active(self, active):
        """True while the tab is visible: shows the grid and arms the picker (the previous tool is restored)."""
        if active == self._active:
            return
        self._active = active
        if active:
            if self._grid is None:
                self._grid = TileGridItem(self.canvas, self)
                self.canvas.extentsChanged.connect(self._grid.update)
                self.canvas.destinationCrsChanged.connect(self._grid.update)
            self._grid.show()
            self._previous_tool = self.canvas.mapTool()
            self.btn_pick.setChecked(True)
        else:
            self.btn_pick.setChecked(False)
            if self._grid is not None:
                self._grid.hide()
        self.canvas.refresh()

    def _pick_toggled(self, on):
        if on:
            if self._tool is None:
                self._tool = TilePickTool(self.canvas, self)
                self._tool.deactivated.connect(self._tool_lost)
            self.canvas.setMapTool(self._tool)
        elif self.canvas.mapTool() is self._tool and self._tool is not None:
            self.canvas.unsetMapTool(self._tool)
            if self._previous_tool is not None:
                try:
                    self.canvas.setMapTool(self._previous_tool)
                except RuntimeError:
                    pass       # the previous tool was deleted

    def _tool_lost(self):
        """Another map tool was chosen in QGIS: the button follows."""
        if self.btn_pick.isChecked() and self.canvas.mapTool() is not self._tool:
            self.btn_pick.blockSignals(True)
            self.btn_pick.setChecked(False)
            self.btn_pick.blockSignals(False)

    def shutdown(self):
        """Plugin unloaded: removes the grid and the tool from the canvas."""
        self.btn_pick.setChecked(False)
        if self._grid is not None:
            try:
                self.canvas.scene().removeItem(self._grid)
            except RuntimeError:
                pass
            self._grid = None
        self._tool = None

    def _to_wgs84(self):
        return QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(),
                                      QgsCoordinateReferenceSystem(WGS84), QgsProject.instance())

    def toggle_point(self, point):
        try:
            p = self._to_wgs84().transform(point)
        except Exception:  # noqa: BLE001
            return
        name = srtm_tiles.tile_name(p.y(), p.x())
        if not srtm_tiles.exists(name):
            self.iface.messageBar().pushMessage("TopoShape", tr("No SRTM tile here (sea or outside 60°N-56°S)."),
                                                level=_level("Info"), duration=3)
            return
        if name in self.selected:
            self.selected.remove(name)
        else:
            self.selected.append(name)
        self._selection_changed()

    def select_rectangle(self, rect, remove=False):
        try:
            box = self._to_wgs84().transformBoundingBox(rect)
        except Exception:  # noqa: BLE001
            return
        names = srtm_tiles.tiles_in_bounds(box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())
        for name in names:
            if remove and name in self.selected:
                self.selected.remove(name)
            elif not remove and name not in self.selected:
                self.selected.append(name)
        self._selection_changed()

    def go_to_place(self):
        place = srtm_tiles.parse_place(self.ed_place.text())
        if place is None:
            self.iface.messageBar().pushMessage(
                "TopoShape", tr("Type “lat, lon” in degrees (for example 45.5, 6.2) or a tile name."),
                level=_level("Warning"), duration=4)
            return
        lat, lon = place
        to_canvas = QgsCoordinateTransform(QgsCoordinateReferenceSystem(WGS84),
                                           self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
        try:
            box = to_canvas.transformBoundingBox(QgsRectangle(lon - 1.5, lat - 1.5, lon + 1.5, lat + 1.5))
        except Exception:  # noqa: BLE001
            return
        self.canvas.setExtent(box)
        self.canvas.refresh()

    def add_basemap(self):
        uri = "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0"
        layer = QgsRasterLayer(uri, "OpenStreetMap", "wms")
        if not layer.isValid():
            self.iface.messageBar().pushMessage("TopoShape", tr("The basemap could not be added."),
                                                level=_level("Warning"), duration=4)
            return
        project = QgsProject.instance()
        project.addMapLayer(layer, False)
        project.layerTreeRoot().insertLayer(-1, layer)

    # ------------------------------------------------------------------ selection list
    def _selection_changed(self):
        self.selected = sorted(set(self.selected))
        self.lst.clear()
        self.lst.addItems(self.selected)
        self._update_summary()
        if self._grid is not None:
            self._grid.update()
        self.canvas.refresh()
        self.changed.emit()

    def remove_selected_items(self):
        for item in self.lst.selectedItems():
            if item.text() in self.selected:
                self.selected.remove(item.text())
        self._selection_changed()

    def clear_selection(self):
        self.selected = []
        self._selection_changed()

    def _update_summary(self):
        n = len(self.selected)
        self.lbl_selection.setText(tr("Selected tiles: %d") % n)
        self.lbl_summary.setText(tr("About %d MB to download (%d tiles).") % (n * TILE_ESTIMATE_MB, n) if n
                                 else tr("Select at least one tile on the map."))
        self.btn_download.setEnabled(n > 0 and self._task is None)

    # ------------------------------------------------------------------ source / token
    def source(self):
        return self.cmb_source.currentData()

    def _source_changed(self, *_):
        key = self.source()
        QgsSettings().setValue(SETTINGS_SOURCE, key)
        self.box_token.setVisible(bool(srtm_download.SOURCES[key]["needs_token"]))

    def _token_changed(self, text):
        self._token = text.strip()

    # ------------------------------------------------------------------ download
    def start_download(self):
        bar = self.iface.messageBar()
        folder = self.folder.filePath().strip()
        key = self.source()
        if not self.selected or self._task is not None:
            return
        if not folder:
            bar.pushMessage("TopoShape", tr("Choose a download folder first."), level=_level("Warning"), duration=5)
            return
        if srtm_download.SOURCES[key]["needs_token"] and not self._token:
            bar.pushMessage("TopoShape", tr("Paste your NASA Earthdata token first (or choose the AWS source)."),
                            level=_level("Warning"), duration=6)
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            bar.pushMessage("TopoShape", tr("Cannot use this folder: %s") % e, level=_level("Critical"), duration=0)
            return
        task = DownloadTask(key, list(self.selected), folder, self._token, self.chk_skip.isChecked())
        task.tile_done.connect(self._on_tile_done)
        task.progressChanged.connect(lambda p: self.bar.setValue(int(p)))
        task.taskCompleted.connect(lambda: self._finished(task))
        task.taskTerminated.connect(lambda: self._finished(task))
        self._task = task
        _tasks.append(task)
        self.bar.setValue(0)
        self.btn_cancel.setEnabled(True)
        self._update_summary()
        self._log(tr("Downloading %d tile(s) into %s") % (len(task.names), folder))
        QgsApplication.taskManager().addTask(task)

    def cancel_download(self):
        if self._task is not None:
            self._task.cancel()

    def _on_tile_done(self, name, ok, text):
        self._log(("✔ %s → %s" if ok else "✘ %s: %s") % (name, text))

    def _finished(self, task):
        if task in _tasks:
            _tasks.remove(task)
        self._task = None
        self.btn_cancel.setEnabled(False)
        self._update_summary()
        bar = self.iface.messageBar()
        if task.cancelled or task.isCanceled():
            bar.pushMessage("TopoShape", tr("Download cancelled."), level=_level("Warning"), duration=4)
        elif task.failed and not task.paths:
            bar.pushMessage("TopoShape", tr("Download failed (see the Log tab)."), level=_level("Critical"),
                            duration=0)
        else:
            self.bar.setValue(100)
            text = tr("%d tile(s) downloaded.") % len(task.paths)
            if task.failed:
                text += " " + tr("%d failed (see the Log tab).") % len(task.failed)
            bar.pushMessage("TopoShape", text, level=_level("Success" if not task.failed else "Warning"),
                            duration=8)
        if task.paths and self.chk_add.isChecked():
            self._add_to_project(task.paths, task.folder)

    def _add_to_project(self, paths, folder):
        project = QgsProject.instance()
        if len(paths) > 1 and self.chk_vrt.isChecked():
            vrt = self._build_vrt(paths, folder)
            if vrt:
                paths = [vrt]
        for path in paths:
            layer = QgsRasterLayer(path, os.path.splitext(os.path.basename(path))[0])
            if layer.isValid():
                project.addMapLayer(layer)
            else:
                log.warning("Downloaded file not readable by QGIS: %s" % path)

    def _build_vrt(self, paths, folder):
        from osgeo import gdal

        names = sorted(os.path.splitext(os.path.basename(p))[0] for p in paths)
        vrt = os.path.join(folder, "srtm_%s_to_%s_%dtiles.vrt" % (names[0], names[-1], len(names)))
        ds = gdal.BuildVRT(vrt, [p for p in paths])
        if ds is None:
            log.warning("Could not build the mosaic %s" % vrt)
            return None
        ds = None      # flushes the file
        self._log(tr("Mosaic: %s") % vrt)
        return vrt
