# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""“Download” tab: pick SRTM tiles on the QGIS map canvas (1° grid, like https://dwtkns.com/srtm30m/) and download
them into a folder chosen by the user."""

import os
import threading
import time

import numpy as np
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject, QgsRasterLayer,
    QgsRectangle, QgsSettings, QgsTask,
)
from qgis.gui import QgsFileWidget, QgsMapCanvasItem, QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QProgressBar, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from . import gebco_download, log, srtm_download, srtm_tiles
from .i18n import tr

WGS84 = "EPSG:4326"
TILE_ESTIMATE_MB = 20          # a gzipped 1° SRTM tile weighs roughly 10-25 MB
GEBCO_BAND_MB = 25             # GEBCO: traffic for one latitude band of 1° (the tiles of a band are read together)
GEBCO_MAX_DRAWN = 6000         # the GEBCO grid has 64 800 cells: it is drawn only once zoomed in
SOURCES = ("srtm", "gebco")
SOURCE_TTL = 300               # seconds a positive availability answer is trusted
SOURCE_RETRY_MS = 60000        # an unavailable source is checked again after this delay
SETTINGS_FOLDER = "TopoShape/downloadFolder"
MAX_SLOW_TILES = 1500          # grids in a CRS other than EPSG:4326 / 3857 are drawn tile by tile
_tasks = []                    # keeps the running download tasks alive
SOURCE_TITLES = {
    "srtm": "SRTM 1″ · land · 30 m",
    "gebco": "GEBCO 2026 · land + sea floor · 450 m",
}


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


def _index_arrays(source="srtm"):
    """(south, west) of every tile of a source as two integer arrays (built once)."""
    if source not in _ARRAYS:
        if source == "gebco":
            south, west = np.meshgrid(np.arange(-90, 90, dtype=np.int32), np.arange(-180, 180, dtype=np.int32),
                                      indexing="ij")
            _ARRAYS[source] = (south.ravel(), west.ravel())
        else:
            corners = [srtm_tiles.parse_tile(n) for n in sorted(srtm_tiles.load_index())]
            arr = np.array(corners, dtype=np.int32).reshape(-1, 2)
            _ARRAYS[source] = (arr[:, 0], arr[:, 1])
    return _ARRAYS[source]


_ARRAYS = {}


def _merc_x(lon):
    return np.asarray(lon, dtype=np.float64) * 20037508.342789244 / 180.0


def _merc_y(lat):
    lat = np.clip(np.asarray(lat, dtype=np.float64), -85.0511287798, 85.0511287798)
    return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * 6378137.0


def _unmerc_y(y):
    return np.degrees(2 * np.arctan(np.exp(np.asarray(y, dtype=np.float64) / 6378137.0)) - np.pi / 2)


class TileGridItem(QgsMapCanvasItem):
    """Draws the 1° tiles of the chosen source over the map canvas (SRTM yellow, GEBCO blue, selected orange)."""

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
        gebco = self._page.source == "gebco"
        souths, wests = _index_arrays(self._page.source)
        keep = (wests + 1 > west) & (wests < east) & (souths + 1 > south) & (souths < north)
        s, w = souths[keep], wests[keep]
        if not len(s):
            return
        if gebco and len(s) > GEBCO_MAX_DRAWN:
            return          # 64 800 cells: the GEBCO grid appears once zoomed in
        base = QColor(90, 170, 255, 60) if gebco else QColor(255, 220, 90, 70)
        selected = {srtm_tiles.parse_tile(n) for n in self._page.selected}
        painter.setRenderHint(painter.RenderHint.Antialiasing, False)
        pen = QPen(QColor(30, 90, 160, 150) if gebco else QColor(150, 120, 20, 150))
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
            painter.setBrush(base)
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
                except Exception:  # noqa: BLE001  # nosec B112
                    continue      # a corner outside the projection's domain
                painter.setBrush(QColor(255, 120, 0, 150) if (int(a), int(b)) in selected else base)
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
    notice = pyqtSignal(str)                   # progress message for the log (worker thread)

    def __init__(self, names, folder, skip_existing, source="srtm"):
        super().__init__(tr("TopoShape: download elevation tiles"), _can_cancel())
        self.names, self.folder, self.skip_existing, self.source = names, folder, skip_existing, source
        self.paths = []
        self.failed = []
        self.cancelled = False
        self._abandoned = False

    def _stopped(self):
        return self._abandoned or self.isCanceled()

    def _notice(self, kind, detail=""):
        if kind == "mirror":
            self.notice.emit(tr("Opening the GEBCO mirror…"))
        else:
            self.notice.emit(tr("The GEBCO mirror is unreachable (%s). Trying the CEDA server…") % detail)

    def _run_gebco(self):
        def on_tile(name, path):
            if not self._abandoned:
                self.paths.append(path)
                self.tile_done.emit(name, True, path)

        try:
            gebco_download.download_tiles(
                self.names, self.folder, srtm_tiles.parse_tile,
                progress=lambda done, total: self.setProgress(100.0 * done / total if total else 100.0),
                cancelled=self._stopped, skip_existing=self.skip_existing, on_tile=on_tile, notice=self._notice)
        except gebco_download.Cancelled:
            self.cancelled = True
            return False
        except Exception as e:  # noqa: BLE001  (a GEBCO read error stops the tiles that were not written yet)
            text = str(e) if isinstance(e, gebco_download.DownloadError) else "%s: %s" % (type(e).__name__, e)
            written = {os.path.basename(p) for p in self.paths}
            for name in self.names:
                if os.path.basename(gebco_download.tile_path(name, self.folder)) not in written:
                    self.failed.append(name)
            self.tile_done.emit(self.failed[0] if self.failed else "GEBCO", False, text)
        return True

    def run(self):
        """The network work runs in a helper thread so that Cancel answers at once even while a read is blocked
        (a slow or stalled server): the task ends immediately and the helper stops by itself at its next check."""
        result = []
        worker = threading.Thread(target=lambda: result.append(self._work()), daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.2)
            if self.isCanceled() and worker.is_alive():
                self._abandoned = True
                self.cancelled = True
                return False
        return result[0] if result else False

    def _work(self):
        if self.source == "gebco":
            return self._run_gebco()
        total = len(self.names)
        for i, name in enumerate(self.names):
            if self._stopped():
                self.cancelled = True
                return False

            def progress(done, size, i=i):
                share = (done / size) if size else 0.0
                self.setProgress(100.0 * (i + min(share, 1.0)) / total)

            try:
                path = srtm_download.download_tile(name, self.folder, progress, self._stopped, self.skip_existing)
                if self._abandoned:
                    return False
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


class WrapCheck(QWidget):
    """A check box whose text wraps (a plain QCheckBox never wraps and widens the whole panel in French)."""

    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._box = QCheckBox()
        self._label = QLabel()
        self._label.setWordWrap(True)
        self._label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._label.mousePressEvent = lambda event: self._box.toggle()
        lay.addWidget(self._box, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self._label, 1)

    def setText(self, text):
        self._label.setText(text)

    def isChecked(self):
        return self._box.isChecked()

    def setChecked(self, on):
        self._box.setChecked(on)


class SourceCheckTask(QgsTask):
    """Asks a source's server, in the background, whether it answers (so that useless downloads are not started)."""

    def __init__(self, source):
        super().__init__(tr("TopoShape: checking the download source"), _can_cancel())
        self.source = source
        self.ok, self.reason = True, ""

    def run(self):
        check = gebco_download.check if self.source == "gebco" else srtm_download.check
        try:
            ok, self.reason = check()
            self.ok = ok is not False         # None = undecided in time: the download is allowed to try
        except Exception as e:  # noqa: BLE001  (an unexpected error is not proof that the source is down)
            log.warning("Source check failed unexpectedly: %s" % e)
            self.ok, self.reason = True, ""
        return True


class DownloadPage(QWidget):
    """The “Download” tab: scrollable content (tiles, destination) and a fixed bar with the progress and buttons."""

    changed = pyqtSignal()

    def __init__(self, iface, log_callback, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._log = log_callback
        self.selected = []
        self._tr_items = []
        self._grid = None
        self._tool = None
        self._previous_tool = None
        self._basemap_id = None
        self._task = None
        self._shut = False
        self._status = {}          # source -> (reachable, reason, time of the check)
        self._checking = set()
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(lambda: self.check_source(True))
        self._build()
        self._sync_basemap()
        self._update_locks()
        QgsProject.instance().layersRemoved.connect(self._layers_removed)
        QgsProject.instance().layersAdded.connect(self._layers_added)
        self.retranslate()

    # ------------------------------------------------------------------ i18n
    def _t(self, setter, text):
        self._tr_items.append((setter, text))
        setter(tr(text))

    def retranslate(self):
        for setter, text in self._tr_items:
            setter(tr(text))
        index = self.cmb_source.currentIndex()
        self.cmb_source.blockSignals(True)
        for i, key in enumerate(SOURCES):
            self.cmb_source.setItemText(i, ("⚠ " if self.unavailable(key) else "") + tr(SOURCE_TITLES[key]))
        self.cmb_source.setCurrentIndex(max(index, 0))
        self.cmb_source.blockSignals(False)
        reason = self._status.get(self.source, (True, ""))[1]
        self.cmb_source.setToolTip(tr("This source is not reachable right now (%s). Try again later or pick another "
                                      "source.") % reason if self.unavailable() else "")
        self._update_summary()

    # ------------------------------------------------------------------ availability of the sources
    def unavailable(self, key=None):
        """True when the last check found the source unreachable."""
        status = self._status.get(key or self.source)
        return bool(status) and not status[0]

    def check_source(self, force=False):
        """Starts a background check of the chosen source (nothing when a recent answer says it is reachable)."""
        key = self.source
        status = self._status.get(key)
        if self._task is not None:           # a download is running: it will tell if the source fails
            return
        if key in self._checking or (not force and status and status[0] and time.time() - status[2] < SOURCE_TTL):
            return
        task = SourceCheckTask(key)
        task.taskCompleted.connect(lambda: self._source_checked(task))
        task.taskTerminated.connect(lambda: self._source_checked(task))
        self._checking.add(key)
        _tasks.append(task)
        QgsApplication.taskManager().addTask(task)

    def _source_checked(self, task):
        if self._shut:
            return
        if task in _tasks:
            _tasks.remove(task)
        if task.source not in self._checking:
            return
        self._checking.discard(task.source)
        if task.isCanceled():
            return
        was_down = self.unavailable(task.source)
        self._status[task.source] = (task.ok, task.reason, time.time())
        if not task.ok:
            log.warning("Source %s unreachable: %s" % (task.source, task.reason))
            self._log("⚠ %s: %s" % (task.source.upper(), task.reason))
            if not was_down and task.source == self.source:
                self.iface.messageBar().pushMessage(
                    "TopoShape", tr("This source is not reachable right now (%s). Try again later or pick another "
                                    "source.") % task.reason, level=_level("Warning"), duration=8)
            self._retry.start(SOURCE_RETRY_MS)
        self.retranslate()

    @property
    def source(self):
        key = self.cmb_source.currentData() if hasattr(self, "cmb_source") else None
        return key if key in SOURCES else "srtm"

    def _folder_changed(self, path):
        QgsSettings().setValue(SETTINGS_FOLDER, path)
        self._update_summary()

    def _source_changed(self, _index):
        """Another source: the selection of the previous one does not apply any more."""
        self.selected = []
        self.retranslate()
        self._selection_changed()
        self.check_source()

    def _tile_exists(self, name):
        if self.source == "gebco":
            return srtm_tiles.parse_tile(name) is not None
        return srtm_tiles.exists(name)

    def _tile_ids(self, west, south, east, north):
        return srtm_tiles.tiles_in_bounds(west, south, east, north, only_existing=self.source != "gebco")

    # ------------------------------------------------------------------ UI
    def _group(self, title):
        box = QGroupBox()
        self._t(box.setTitle, title)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 14, 12, 12)
        lay.setSpacing(10)
        return box, lay

    @staticmethod
    def _tall(button, height=34):
        button.setMinimumHeight(height)
        return button

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        scroll.setWidget(content)
        v = QVBoxLayout(content)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(12)
        root.addWidget(scroll, 1)

        # ---- tiles
        box, lay = self._group("Tiles")
        lbl = QLabel()
        self._t(lbl.setText, "Elevation source")
        lay.addWidget(lbl)
        self.cmb_source = QComboBox()
        self.cmb_source.setMinimumHeight(30)
        self.cmb_source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_source.setMinimumContentsLength(12)
        for key in SOURCES:
            self.cmb_source.addItem("", key)
        self.cmb_source.currentIndexChanged.connect(self._source_changed)
        lay.addWidget(self.cmb_source)
        self.lbl_help = QLabel()
        self.lbl_help.setWordWrap(True)
        self.lbl_help.setEnabled(False)
        self._t(self.lbl_help.setText,
                "Show the tile grid, then click a tile to select it or drag a rectangle to select every tile "
                "inside (Ctrl+drag unselects). Zoom with the mouse wheel, pan with the middle button.")
        lay.addWidget(self.lbl_help)
        self.btn_pick = self._tall(QPushButton())
        self.btn_pick.setCheckable(True)
        self._t(self.btn_pick.setText, "Pick tiles on the map")
        self._t(self.btn_pick.setToolTip, "Click to show the tile grid and pick tiles; click again to hide it. "
                "Add a basemap first.")
        self.btn_pick.toggled.connect(self._pick_toggled)
        lay.addWidget(self.btn_pick)
        self.btn_osm = self._tall(QPushButton())
        self.btn_osm.setCheckable(True)
        self._t(self.btn_osm.setText, "Add a basemap")
        self._t(self.btn_osm.setToolTip,
                "Click to add an OpenStreetMap layer under your layers; click again to remove it")
        self.btn_osm.toggled.connect(self._basemap_toggled)
        lay.addWidget(self.btn_osm)
        self.ed_place = QLineEdit()
        self.ed_place.setMinimumHeight(30)
        self._t(self.ed_place.setPlaceholderText, "“lat, lon” or tile (N45E006)")
        self.ed_place.returnPressed.connect(self.go_to_place)
        self.btn_go = self._tall(QPushButton(), 30)
        self._t(self.btn_go.setText, "Go")
        self._t(self.btn_go.setToolTip, "Centre the map on these coordinates or this tile (same as Enter)")
        self.btn_go.clicked.connect(self.go_to_place)
        place_row = QHBoxLayout()
        place_row.setSpacing(10)
        place_row.addWidget(self.ed_place, 1)
        place_row.addWidget(self.btn_go)
        lay.addLayout(place_row)
        self.lbl_selection = QLabel()
        lay.addWidget(self.lbl_selection)
        self.lst = QListWidget()
        self.lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.lst.setMinimumHeight(50)
        self.lst.setMaximumHeight(64)
        lay.addWidget(self.lst)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.btn_remove = self._tall(QPushButton(), 30)
        self._t(self.btn_remove.setText, "Remove")
        self.btn_remove.clicked.connect(self.remove_selected_items)
        self.btn_clear = self._tall(QPushButton(), 30)
        self._t(self.btn_clear.setText, "Clear")
        self.btn_clear.clicked.connect(self.clear_selection)
        row.addWidget(self.btn_remove, 1)
        row.addWidget(self.btn_clear, 1)
        lay.addLayout(row)
        v.addWidget(box)

        # ---- destination
        box, lay = self._group("Download")
        lbl = QLabel()
        self._t(lbl.setText, "Download folder")
        lay.addWidget(lbl)
        self.folder = QgsFileWidget()
        self.folder.setMinimumHeight(30)
        try:
            self.folder.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        except AttributeError:
            self.folder.setStorageMode(QgsFileWidget.GetDirectory)
        self._t(self.folder.setDialogTitle, "Choose the download folder")
        self.folder.setFilePath(QgsSettings().value(SETTINGS_FOLDER, "") or "")
        self.folder.fileChanged.connect(self._folder_changed)
        lay.addWidget(self.folder)
        self.chk_skip = WrapCheck()
        self._t(self.chk_skip.setText, "Skip tiles already in the folder")
        self.chk_skip.setChecked(True)
        self.chk_add = WrapCheck()
        self._t(self.chk_add.setText, "Add the tiles to the project when done")
        self.chk_add.setChecked(True)
        self.chk_vrt = WrapCheck()
        self._t(self.chk_vrt.setText, "Combine several tiles into one virtual mosaic (.vrt)")
        self.chk_vrt.setChecked(True)
        for chk in (self.chk_skip, self.chk_add, self.chk_vrt):
            lay.addWidget(chk)
        v.addWidget(box)
        v.addStretch(1)

        # ---- fixed bar: summary, progress, buttons
        bottom = QVBoxLayout()
        bottom.setContentsMargins(6, 0, 6, 6)
        bottom.setSpacing(8)
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        bottom.addWidget(self.lbl_summary)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        bottom.addWidget(self.bar)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.btn_download = self._tall(QPushButton())
        self._t(self.btn_download.setText, "Download")
        self.btn_download.clicked.connect(self.start_download)
        self.btn_cancel = self._tall(QPushButton())
        self._t(self.btn_cancel.setText, "Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_download)
        row.addWidget(self.btn_download, 2)
        row.addWidget(self.btn_cancel, 1)
        bottom.addLayout(row)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ canvas
    @property
    def canvas(self):
        return self.iface.mapCanvas()

    def set_active(self, active):
        """False when the tab is hidden or the panel closed: the grid and the picker are switched off."""
        if not active:
            self.btn_pick.setChecked(False)
        else:
            self.check_source()

    def _pick_toggled(self, on):
        if on:
            if self._grid is None:
                self._grid = TileGridItem(self.canvas, self)
                self.canvas.extentsChanged.connect(self._grid.update)
                self.canvas.destinationCrsChanged.connect(self._grid.update)
            if self._tool is None:
                self._tool = TilePickTool(self.canvas, self)
                self._tool.deactivated.connect(self._tool_lost)
            self._grid.show()
            self._grid.update()
            if self.canvas.mapTool() is not self._tool:
                self._previous_tool = self.canvas.mapTool()
            self.canvas.setMapTool(self._tool)
        else:
            if self._grid is not None:
                self._grid.hide()
            if self._tool is not None and self.canvas.mapTool() is self._tool:
                self.canvas.unsetMapTool(self._tool)
                if self._previous_tool is not None:
                    try:
                        self.canvas.setMapTool(self._previous_tool)
                    except RuntimeError:
                        pass       # the previous tool was deleted
            self._previous_tool = None

    def _tool_lost(self):
        """Another map tool was chosen in QGIS: the grid disappears and the button follows."""
        if self.btn_pick.isChecked() and self.canvas.mapTool() is not self._tool:
            self.btn_pick.blockSignals(True)
            self.btn_pick.setChecked(False)
            self.btn_pick.blockSignals(False)
            if self._grid is not None:
                self._grid.hide()
            self._previous_tool = None

    def _keep_view(self):
        """Remembers the visible area; the returned function puts it back (QGIS zooms to the full extent when the
        first layer is added and may change the project CRS)."""
        extent = self.canvas.extent()
        crs = self.canvas.mapSettings().destinationCrs()

        def restore():
            try:
                box = extent
                now = self.canvas.mapSettings().destinationCrs()
                if now != crs:
                    box = QgsCoordinateTransform(crs, now, QgsProject.instance()).transformBoundingBox(extent)
                if box.isEmpty() or not box.isFinite():
                    return
                self.canvas.setExtent(box)
                self.canvas.refresh()
            except Exception:       # a failed restore must never break the toggle
                pass
        return restore

    def _basemap_toggled(self, on):
        restore = self._keep_view()
        try:
            self._toggle_basemap(on)
        finally:
            restore()
            QTimer.singleShot(0, restore)       # QGIS may zoom again once the layer list is processed

    def _toggle_basemap(self, on):
        project = QgsProject.instance()
        if on:
            if self._find_basemap():          # an OpenStreetMap layer is already in the project: use it
                self._sync_basemap()
                self._update_locks()
                return
            uri = "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0"
            layer = QgsRasterLayer(uri, "OpenStreetMap", "wms")
            if not layer.isValid():
                self.btn_osm.blockSignals(True)
                self.btn_osm.setChecked(False)
                self.btn_osm.blockSignals(False)
                self.iface.messageBar().pushMessage("TopoShape", tr("The basemap could not be added."),
                                                    level=_level("Warning"), duration=4)
                self._update_locks()
                return
            project.addMapLayer(layer, False)
            project.layerTreeRoot().insertLayer(-1, layer)
            self._basemap_id = layer.id()
            self._update_locks()
        elif self._basemap_id:
            if project.mapLayer(self._basemap_id) is not None:
                project.removeMapLayer(self._basemap_id)
            self._basemap_id = None
            self._update_locks()

    @staticmethod
    def _find_basemap():
        """Id of an OpenStreetMap raster layer of the project (added by this plugin or by the user), or None."""
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsRasterLayer) and "openstreetmap" in layer.source().lower():
                return layer.id()
        return None

    def _sync_basemap(self):
        """The basemap button follows the project: checked as soon as an OpenStreetMap layer is there, so that the
        tiles can be picked on a map the user had already added."""
        self._basemap_id = self._find_basemap()
        self.btn_osm.blockSignals(True)
        self.btn_osm.setChecked(self._basemap_id is not None)
        self.btn_osm.blockSignals(False)

    def _layers_added(self, _layers):
        if not self._shut:
            self._sync_basemap()
            self._update_locks()

    def _layers_removed(self, _ids):
        """A layer was removed from the project (maybe the basemap, from the Layers panel): the button follows."""
        if not self._shut:
            self._sync_basemap()
            self._update_locks()

    def _update_locks(self):
        """The tile picker needs the basemap; while a download runs everything but Cancel is locked."""
        busy = self._task is not None
        if not self.btn_osm.isChecked() and self.btn_pick.isChecked():
            self.btn_pick.setChecked(False)
        self.btn_pick.setEnabled(self.btn_osm.isChecked() and not busy)
        if busy and self.btn_pick.isChecked():
            self.btn_pick.setChecked(False)
        for widget in (self.cmb_source, self.btn_osm, self.ed_place, self.btn_go, self.lst, self.btn_remove,
                       self.btn_clear, self.folder, self.chk_skip, self.chk_add, self.chk_vrt):
            widget.setEnabled(not busy)

    def shutdown(self):
        """Plugin unloaded: removes the grid and the tool from the canvas."""
        try:
            QgsProject.instance().layersRemoved.disconnect(self._layers_removed)
            QgsProject.instance().layersAdded.disconnect(self._layers_added)
        except (TypeError, RuntimeError):
            pass
        self._shut = True
        self._retry.stop()
        for task in list(_tasks):        # no callback may reach the widgets once the plugin is unloaded
            if isinstance(task, (DownloadTask, SourceCheckTask)):
                task.cancel()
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
        if not self._tile_exists(name):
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
        names = self._tile_ids(box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())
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

    # ------------------------------------------------------------------ selection list
    def _selection_changed(self):
        self.selected = sorted(set(self.selected))
        self.lst.clear()
        self.lst.addItems(self.selected)
        if self._task is None:
            self.bar.setValue(0)
        self._update_summary()
        if self._grid is not None:
            self._grid.update()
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
        if self.source == "gebco":
            bands = len({srtm_tiles.parse_tile(name)[0] for name in self.selected})
            mb = bands * GEBCO_BAND_MB
        else:
            mb = n * TILE_ESTIMATE_MB
        down = self.unavailable()
        if down:
            self.lbl_summary.setText(tr("This source is not reachable right now (%s). Try again later or pick "
                                        "another source.") % self._status[self.source][1])
        elif not n:
            self.lbl_summary.setText(tr("Select at least one tile on the map."))
        elif not self.folder.filePath().strip():
            self.lbl_summary.setText(tr("Choose a download folder first."))
        else:
            self.lbl_summary.setText(tr("About %d MB to download (%d tile(s)).") % (mb, n))
        self.btn_download.setEnabled(n > 0 and self._task is None and bool(self.folder.filePath().strip())
                                     and not down)

    # ------------------------------------------------------------------ download
    def start_download(self):
        bar = self.iface.messageBar()
        folder = self.folder.filePath().strip()
        if not self.selected or self._task is not None:
            return
        if self.unavailable():
            self.check_source(True)
            bar.pushMessage("TopoShape", tr("This source is not reachable right now (%s). Try again later or pick "
                                            "another source.") % self._status[self.source][1],
                            level=_level("Warning"), duration=6)
            return
        if not folder:
            bar.pushMessage("TopoShape", tr("Choose a download folder first."), level=_level("Warning"), duration=5)
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            bar.pushMessage("TopoShape", tr("Cannot use this folder: %s") % e, level=_level("Critical"), duration=0)
            return
        task = DownloadTask(list(self.selected), folder, self.chk_skip.isChecked(), self.source)
        task.tile_done.connect(self._on_tile_done)
        task.notice.connect(self._log)
        task.progressChanged.connect(lambda p: self.bar.setValue(int(p)))
        task.taskCompleted.connect(lambda: self._finished(task))
        task.taskTerminated.connect(lambda: self._finished(task))
        self._task = task
        _tasks.append(task)
        self.bar.setValue(0)
        self.btn_cancel.setEnabled(True)
        self._update_locks()
        self._update_summary()
        self._log(tr("Downloading %d tile(s) into %s") % (len(task.names), folder))
        QgsApplication.taskManager().addTask(task)

    def cancel_download(self):
        if self._task is not None:
            self.btn_cancel.setEnabled(False)
            self.lbl_summary.setText(tr("Cancelling…"))
            self._task.cancel()

    def _on_tile_done(self, name, ok, text):
        self._log(("✔ %s → %s" if ok else "✘ %s: %s") % (name, text))

    def _finished(self, task):
        if self._shut:
            return
        if task in _tasks:
            _tasks.remove(task)
        self._task = None
        self.btn_cancel.setEnabled(False)
        self._update_locks()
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

        names = sorted(os.path.splitext(os.path.basename(p))[0].replace("GEBCO_", "") for p in paths)
        prefix = "gebco" if self.source == "gebco" else "srtm"
        vrt = os.path.join(folder, "%s_%s_to_%s_%dtiles.vrt" % (prefix, names[0], names[-1], len(names)))
        ds = gdal.BuildVRT(vrt, list(paths))
        if ds is None:
            log.warning("Could not build the mosaic %s" % vrt)
            return None
        ds = None      # flushes the file
        self._log(tr("Mosaic: %s") % vrt)
        return vrt
