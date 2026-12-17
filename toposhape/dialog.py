# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""TopoShape panel, modelled on the QGIS Processing dialogs (bilingual EN/FR, English by default)."""

import dataclasses
import os
import re
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsIconUtils, QgsProject, QgsRasterLayer
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsFileWidget
from qgis.PyQt.QtCore import QSize, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSlider, QTabWidget, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from . import core, detect, i18n, log, updates
from .about import SUPPORT_URL, about_html
from .download_tab import DownloadPage
from .i18n import tr
from .palette_widget import PaletteEditor, _icon_button
from .preview import LivePreview

PLACEHOLDER = "Select an SRTM layer…"

TOOLTIP_ROLE = 3  # Qt.ToolTipRole (same value in Qt5 and Qt6)
ICON = os.path.join(os.path.dirname(__file__), "icon.svg")


def _msg_level(name):
    try:
        return getattr(Qgis.MessageLevel, name)
    except AttributeError:
        return getattr(Qgis, name)


def _storage_save():
    return QgsFileWidget.StorageMode.SaveFile


class LabeledSlider(QWidget):
    """Slider + numeric field (direct typing or up/down arrows) + reset button.
    The field is the reference: it accepts finer values than the slider step."""

    valueChanged = pyqtSignal(float)

    def __init__(self, lo, hi, value, decimals=1, step=1.0, suffix="", arrow_step=None, parent=None):
        super().__init__(parent)
        self._lo, self._step = float(lo), float(step)
        self._default = float(value)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, int(round((hi - lo) / step)))
        self._spin = QgsDoubleSpinBox()
        self._spin.setRange(lo, hi)
        self._spin.setDecimals(decimals)
        self._spin.setSingleStep(arrow_step if arrow_step else step)
        self._spin.setSuffix(suffix)
        self._spin.setKeyboardTracking(False)       # typed values are applied on validation
        self._spin.setShowClearButton(False)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._spin.setMinimumWidth(82)
        self._reset = QToolButton()
        self._reset.setAutoRaise(True)
        self._reset.setIcon(QgsApplication.getThemeIcon("/mActionUndo.svg"))
        self._reset.clicked.connect(self.reset)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._slider, 1)
        lay.addWidget(self._spin)
        lay.addWidget(self._reset)
        self._slider.valueChanged.connect(self._from_slider)
        self._spin.valueChanged.connect(self._from_spin)
        self._spin.setValue(value)
        self._sync_slider()
        self._refresh()
        self.retranslate()

    def retranslate(self):
        self._reset.setToolTip(tr("Reset to default value"))

    def _sync_slider(self):
        self._slider.blockSignals(True)
        self._slider.setValue(int(round((self._spin.value() - self._lo) / self._step)))
        self._slider.blockSignals(False)

    def _refresh(self):
        self._reset.setEnabled(abs(self.value() - self._default) > 1e-9)

    def _from_slider(self, i):
        self._spin.blockSignals(True)
        self._spin.setValue(round(self._lo + i * self._step, 6))
        self._spin.blockSignals(False)
        self._refresh()
        self.valueChanged.emit(self.value())

    def _from_spin(self, v):
        self._sync_slider()
        self._refresh()
        self.valueChanged.emit(self.value())

    def value(self):
        return round(self._spin.value(), 6)

    def setValue(self, v):
        self._spin.setValue(float(v))     # triggers _from_spin when the value changes
        self._sync_slider()
        self._refresh()

    def reset(self):
        self.setValue(self._default)


class ReliefDialog(QWidget):
    """TopoShape panel, hosted in a QgsDockWidget docked on the right of the QGIS window."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.dock = None   # set by the plugin
        self.iface = iface
        self._last_path = None
        self._task = None
        self._t0 = 0.0
        self._tr_items = []     # (setter, English source text), re-applied on language change
        self._sliders = []
        self.setWindowTitle(tr("TopoShape - Reveal relief"))
        self.setWindowIcon(QIcon(ICON))
        self.setMinimumWidth(270)       # small enough not to stop the user from shrinking the QGIS window
        self.preview = LivePreview(iface, self)
        self._build()
        self.refresh_layers()
        i18n.add_listener(self.retranslate)
        # the layer list follows the project: layers loaded or removed after the panel opened are picked up
        self._project_timer = QTimer(self)
        self._project_timer.setSingleShot(True)
        self._project_timer.timeout.connect(self.refresh_layers)
        project = QgsProject.instance()
        project.layersAdded.connect(self._schedule_refresh)
        project.layersRemoved.connect(self._schedule_refresh)

    def _schedule_refresh(self, *_):
        self._project_timer.start(200)    # debounced: several layers are often added at once

    def disconnect_project(self):
        """Stops following the project (plugin unloaded)."""
        project = QgsProject.instance()
        for sig in (project.layersAdded, project.layersRemoved):
            try:
                sig.disconnect(self._schedule_refresh)
            except (TypeError, RuntimeError):
                pass   # already disconnected
        self._project_timer.stop()

    # ------------------------------------------------------------------ i18n helpers
    def _t(self, setter, text):
        """Registers a translatable text and applies it now."""
        self._tr_items.append((setter, text))
        setter(tr(text))

    def _label(self, text, layout):
        lbl = QLabel()
        self._t(lbl.setText, text)
        layout.addWidget(lbl)
        return lbl

    def _slider(self, *args, **kwargs):
        w = LabeledSlider(*args, **kwargs)
        self._sliders.append(w)
        return w

    def sizeHint(self):
        return QSize(380, 700)          # comfortable width when the panel is first docked

    def retranslate(self):
        """Language change: refresh every registered text."""
        for setter, text in self._tr_items:
            setter(tr(text))
        for w in self._sliders:
            w.retranslate()
        self.palette.retranslate()
        self.setWindowTitle(tr("TopoShape - Reveal relief"))
        self._retitle_tabs()
        self.download.retranslate()
        self.about.setHtml(about_html(i18n.language()))
        self.btn_en.blockSignals(True)
        self.btn_fr.blockSignals(True)
        self.btn_en.setChecked(i18n.language() == "en")
        self.btn_fr.setChecked(i18n.language() == "fr")
        self.btn_en.blockSignals(False)
        self.btn_fr.blockSignals(False)
        self.refresh_layers()      # placeholder, "(disk)" suffixes and the info line

    def _retitle_tabs(self):
        for page, text in ((self._settings_page, "Settings"), (self.download, "Download"), (self.log_page, "Log"),
                           (self.about_page, "About")):
            self.tabs.setTabText(self.tabs.indexOf(page), tr(text))
        self.log_tabs.setTabText(0, tr("Processing"))
        self.log_tabs.setTabText(1, tr("Download"))

    def _update_download_active(self):
        """The tile grid is shown on the map only while the Download tab is visible."""
        self.download.set_active(self.isVisible() and self.tabs.currentWidget() is self.download)

    def _on_updates_toggled(self, checked):
        """Optional update repository (anbmng.com): added/removed in the QGIS plugin manager settings."""
        updates.set_wanted(checked)
        bar = self.iface.messageBar()
        if checked:
            if updates.register_repository():
                bar.pushMessage("TopoShape", tr("The anbmng.com repository was added: QGIS will report new "
                                                "versions (reopen the plugin manager to see it)"),
                                level=_msg_level("Info"), duration=8)
        elif updates.unregister_repository():
            bar.pushMessage("TopoShape", tr("The anbmng.com repository was removed"),
                            level=_msg_level("Info"), duration=5)

    def _on_language_button(self, code, checked):
        if checked:
            i18n.set_language(code)

    # ------------------------------------------------------------------ UI
    def _build(self):
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Settings tab (scroll area, label above each field)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        scroll.setWidget(page)
        v = QVBoxLayout(page)

        # language toggle (above the input layer section)
        lang_row = QHBoxLayout()
        lang_row.addStretch(1)
        self.btn_en, self.btn_fr = QPushButton("EN"), QPushButton("FR")
        group = QButtonGroup(self)
        group.setExclusive(True)
        for b in (self.btn_en, self.btn_fr):
            b.setCheckable(True)
            b.setFixedWidth(46)
            b.setStyleSheet("QPushButton:checked { background-color: #589632; color: white; font-weight: bold; }")
            group.addButton(b)
            lang_row.addWidget(b)
        self.btn_en.setChecked(i18n.language() == "en")
        self.btn_fr.setChecked(i18n.language() == "fr")
        self.btn_en.toggled.connect(lambda c: self._on_language_button("en", c))
        self.btn_fr.toggled.connect(lambda c: self._on_language_button("fr", c))
        v.addLayout(lang_row)

        self._label("Input layer (SRTM DEM)", v)
        row = QHBoxLayout()
        self.cmb = QComboBox()
        self.btn_browse = QToolButton()
        self.btn_browse.setText("…")
        self._t(self.btn_browse.setToolTip, "Select an SRTM raster from disk…")
        self.btn_clear = _icon_button(["/mIconClearText.svg", "/mActionDeleteSelected.svg"], "✕", "")
        self._t(self.btn_clear.setToolTip, "Remove the raster selection")
        self.btn_clear.clicked.connect(lambda: self.cmb.setCurrentIndex(0))
        row.addWidget(self.cmb, 1)
        row.addWidget(self.btn_clear)
        row.addWidget(self.btn_browse)
        v.addLayout(row)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setEnabled(False)
        v.addWidget(self.lbl_info)

        self.chk_live = QCheckBox()
        self._t(self.chk_live.setText, "Live preview (visible map area)")
        self._t(self.chk_live.setToolTip,
                "Automatically recomputes the preview layer whenever a setting changes or the map is panned or "
                "zoomed. “Run” computes the full image.")
        self.chk_live.setChecked(True)
        v.addWidget(self.chk_live)

        self._label("Relief detail level", v)
        self.sl_detail = self._slider(0, 100, 0, 0, 1, " %")
        v.addWidget(self.sl_detail)

        self._label("Rendering mode (gray relief → color)", v)
        self.sl_color = self._slider(0, 100, 0, 0, 1, " %")
        self._t(self.sl_color.setToolTip, "0 %: grayscale relief — 100 %: full color (elevation + relief)")
        v.addWidget(self.sl_color)

        # ---- elevation palette: unrolls under the sliders when the color share is > 0
        self.box_palette = QWidget()
        pv = QVBoxLayout(self.box_palette)
        pv.setContentsMargins(0, 0, 0, 0)
        self._label("Elevation palette", pv)
        self.palette = PaletteEditor()
        pv.addWidget(self.palette)
        self.btn_legend = QPushButton()
        self._t(self.btn_legend.setText, "Export legend (image)…")
        self._t(self.btn_legend.setToolTip, "Saves the elevation color bar as a PNG or JPEG image")
        self.btn_legend.clicked.connect(self.export_legend)
        pv.addWidget(self.btn_legend)
        v.addWidget(self.box_palette)

        # ---- relief definition (collapsed by default)
        self.adv = QgsCollapsibleGroupBox()
        self._t(self.adv.setTitle, "Relief definition")
        self.adv.setObjectName("topo_definition_relief")
        self.adv.setSaveCollapsedState(False)   # avoids sharing a remembered state between groups
        av = QVBoxLayout(self.adv)
        self.sp_z = self._slider(0.1, 20, 1.0, 2, 0.1, " ×", 0.01)
        self.sp_az = self._slider(0, 360, 315, 0, 1, "°")
        self.sp_alt = self._slider(5, 85, 40, 0, 1, "°")
        self.sp_spread = self._slider(0, 180, 90, 0, 1, "°")
        for text, w in (("Z factor (vertical exaggeration)", self.sp_z),
                        ("Light azimuth (°)", self.sp_az),
                        ("Light altitude (°)", self.sp_alt),
                        ("Light spread (°, 0 = classic hillshade)", self.sp_spread)):
            self._label(text, av)
            av.addWidget(w)
        v.addWidget(self.adv)

        # ---- image adjustments (collapsed by default)
        self.grp_color = QgsCollapsibleGroupBox()
        self._t(self.grp_color.setTitle, "Image adjustments")
        self.grp_color.setObjectName("topo_reglages_image")
        self.grp_color.setSaveCollapsedState(False)
        cv = QFormLayout(self.grp_color)
        self.sl_bright = self._slider(-100, 100, 0, 0, 1)
        self.sl_sat = self._slider(-100, 100, 0, 0, 1)
        self.sl_contrast = self._slider(-100, 100, 0, 0, 1)
        self.sl_gamma = self._slider(0.1, 10.0, 1.0, 2, 0.1, "", 0.01)
        for text, w in (("Brightness", self.sl_bright), ("Saturation", self.sl_sat),
                        ("Contrast", self.sl_contrast), ("Gamma", self.sl_gamma)):
            lbl = QLabel()
            self._t(lbl.setText, text)
            cv.addRow(lbl, w)
        self.chk_invert = QCheckBox()
        self._t(self.chk_invert.setText, "Invert colors")
        cv.addRow("", self.chk_invert)
        v.addWidget(self.grp_color)
        self.adv.setCollapsed(True)
        self.grp_color.setCollapsed(True)

        # ---- output
        self._label("Revealed relief", v)
        self.out = QgsFileWidget()
        self.out.setStorageMode(_storage_save())
        self.out.setFilter("GeoTIFF (*.tif *.tiff)")
        self._t(self.out.setDialogTitle, "Save the relief")
        self._t(self.out.lineEdit().setPlaceholderText, "[Save to a temporary file]")
        v.addWidget(self.out)
        self.chk_open = QCheckBox()
        self._t(self.chk_open.setText, "Open the output file after running")
        self.chk_open.setChecked(True)
        v.addWidget(self.chk_open)
        v.addStretch(1)
        self._settings_page = scroll
        self.tabs.addTab(scroll, "")

        # ---- Download tab (SRTM tiles picked on the map canvas)
        self.download = DownloadPage(self.iface, self._log_download)
        self.tabs.addTab(self.download, "")
        self.tabs.currentChanged.connect(lambda _i: self._update_download_active())

        # ---- Log tab
        page_log = QWidget()
        lv = QVBoxLayout(page_log)
        lv.setContentsMargins(0, 0, 0, 0)
        self.log = QTextEdit()                 # relief processing
        self.log.setReadOnly(True)
        self.log_dl = QTextEdit()              # downloads (separate, so that one never erases the other)
        self.log_dl.setReadOnly(True)
        self.log_tabs = QTabWidget()
        self.log_tabs.addTab(self.log, "")
        self.log_tabs.addTab(self.log_dl, "")
        lv.addWidget(self.log_tabs, 1)
        tb = QHBoxLayout()
        tb.addStretch(1)
        self.btn_log_save = _icon_button(["/mActionFileSave.svg"], "💾", "")
        self.btn_log_copy = _icon_button(["/mActionEditCopy.svg"], "⧉", "")
        self.btn_log_clear = _icon_button(["/console/iconClearConsole.svg", "/mActionDeleteSelected.svg"], "✖", "")
        self._t(self.btn_log_save.setToolTip, "Save the log to a file")
        self._t(self.btn_log_copy.setToolTip, "Copy the log to the clipboard")
        self._t(self.btn_log_clear.setToolTip, "Clear the log")
        for b in (self.btn_log_save, self.btn_log_copy, self.btn_log_clear):
            b.setAutoRaise(True)
            tb.addWidget(b)
        lv.addLayout(tb)
        self.log_page = page_log
        self.tabs.addTab(page_log, "")
        self.btn_log_save.clicked.connect(self.save_log)
        self.btn_log_copy.clicked.connect(lambda: QgsApplication.clipboard().setText(self._current_log().toPlainText()))
        self.btn_log_clear.clicked.connect(lambda: self._current_log().clear())

        # ---- About tab
        page_about = QWidget()
        abv = QVBoxLayout(page_about)
        abv.setContentsMargins(0, 0, 0, 0)
        self.chk_updates = QCheckBox()
        self._t(self.chk_updates.setText, "Updates from anbmng.com (optional)")
        self._t(self.chk_updates.setToolTip,
                "Adds the anbmng.com plugin repository to QGIS (Plugins > Manage and Install Plugins > Settings): "
                "QGIS then tells you when a new version is available. TopoShape sends nothing itself. "
                "Unticking removes the repository.")
        self.chk_updates.setChecked(updates.wants_updates())   # off by default
        self.chk_updates.toggled.connect(self._on_updates_toggled)
        abv.addWidget(self.chk_updates)
        self.about = QTextBrowser()
        self.about.setOpenExternalLinks(True)
        abv.addWidget(self.about, 1)
        self.about_page = page_about
        self.tabs.addTab(page_about, "")
        self._retitle_tabs()
        self.about.setHtml(about_html(i18n.language()))

        # ---- progress + buttons
        pr = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.btn_cancel = QPushButton()
        self._t(self.btn_cancel.setText, "Cancel")
        self.btn_cancel.setEnabled(False)
        pr.addWidget(self.bar, 1)
        pr.addWidget(self.btn_cancel)
        root.addLayout(pr)

        hb = QHBoxLayout()
        self.btn_run = QPushButton()
        self._t(self.btn_run.setText, "Run")
        self.btn_run.setDefault(True)
        self.btn_close = QPushButton()
        self._t(self.btn_close.setText, "Close")
        self.btn_reset = QPushButton()
        self._t(self.btn_reset.setText, "Reset")
        self._t(self.btn_reset.setToolTip, "Reset all settings to their default values")
        self.btn_reset.clicked.connect(self.reset_all)
        hb.addWidget(self.btn_reset)
        hb.addStretch(1)
        for b in (self.btn_run, self.btn_close):
            hb.addWidget(b)
        root.addLayout(hb)

        # opens the donation page in the external browser; nothing is stored or sent by the plugin
        self.btn_support = QPushButton()
        self._t(self.btn_support.setText, "Support TopoShape")
        self._t(self.btn_support.setToolTip, "Support the development of TopoShape (opens the donation page)")
        self.btn_support.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SUPPORT_URL)))
        root.addWidget(self.btn_support)

        self.btn_browse.clicked.connect(self.browse)
        self.btn_close.clicked.connect(self.reject)
        self.btn_run.clicked.connect(self.run)
        self.btn_cancel.clicked.connect(self.cancel)
        self.cmb.currentIndexChanged.connect(self._on_source_changed)
        self.sl_detail.valueChanged.connect(self._on_level_changed)
        self.sl_color.valueChanged.connect(self._on_mode_changed)
        # --- live preview: any setting change triggers a recomputation
        self.chk_live.toggled.connect(self._live_sync)
        for sig in (self.sl_detail.valueChanged, self.sl_color.valueChanged, self.palette.changed,
                    self.sp_az.valueChanged, self.sp_alt.valueChanged, self.sp_spread.valueChanged,
                    self.sp_z.valueChanged, self.sl_bright.valueChanged, self.sl_sat.valueChanged,
                    self.sl_contrast.valueChanged, self.sl_gamma.valueChanged, self.chk_invert.toggled):
            sig.connect(self._live_request)
        self._on_level_changed()
        self._on_mode_changed()

    # ------------------------------------------------------------- sources
    def _add_item(self, text, path, name, disk, icon=None):
        self.cmb.addItem(text, {"path": path, "name": name, "disk": disk})
        i = self.cmb.count() - 1
        self.cmb.setItemData(i, path, TOOLTIP_ROLE)
        if icon is not None:
            self.cmb.setItemIcon(i, icon)

    def refresh_layers(self):
        """Lists only the SRTM rasters loaded in QGIS (+ files picked from disk)."""
        entries = [self.cmb.itemData(i) for i in range(self.cmb.count()) if self.cmb.itemData(i)]
        disk = [d for d in entries if d["disk"]]
        current = self.current()
        self.cmb.blockSignals(True)
        self.cmb.clear()
        self.cmb.addItem(tr(PLACEHOLDER), None)   # the panel opens with no layer preselected
        sel = 0
        for lyr in QgsProject.instance().mapLayers().values():
            if not (isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal"):
                continue
            try:
                path = lyr.source().split("|")[0]
                if not detect.check_srtm(path)[0]:
                    continue
            except Exception:  # noqa: BLE001  (one odd layer must not break the list; the cause goes to the log)
                log.warning("Layer “%s” skipped:\n%s" % (lyr.name(), traceback.format_exc()))
                continue
            crs = lyr.crs().authid()
            self._add_item("%s [%s]" % (lyr.name(), crs) if crs else lyr.name(),
                           path, lyr.name(), False, QgsIconUtils.iconForLayer(lyr))
        for d in disk:
            self._add_item("%s  %s" % (d["name"], tr("(disk)")), d["path"], d["name"], True)
        if current:   # keep the user's selection if it still exists
            for i in range(1, self.cmb.count()):
                if self.cmb.itemData(i)["path"] == current["path"]:
                    sel = i
        self.cmb.setCurrentIndex(sel)
        self.cmb.blockSignals(False)
        self._on_source_changed()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Select an SRTM DEM"), "",
            tr("Rasters (*.tif *.tiff *.hgt *.img *.vrt *.asc);;All files (*)"))
        if not path:
            return
        ok, why = detect.check_srtm(path)
        if not ok:
            self.lbl_info.setText(tr("⚠ “%s” is not recognized as an SRTM DEM: %s.")
                                  % (os.path.basename(path), tr(why)))
            return
        for i in range(1, self.cmb.count()):
            if os.path.normcase(self.cmb.itemData(i)["path"]) == os.path.normcase(path):
                self.cmb.setCurrentIndex(i)
                return
        name = os.path.splitext(os.path.basename(path))[0]
        self._add_item("%s  %s" % (name, tr("(disk)")), path, name, True)
        self.cmb.setCurrentIndex(self.cmb.count() - 1)

    def current(self):
        return self.cmb.currentData() if self.cmb.count() else None

    def _on_source_changed(self):
        d = self.current()
        self._update_run_state()
        if d is None:
            self._last_path = None
            self.lbl_info.setText("" if self.cmb.count() > 1 else
                                  tr("No SRTM raster loaded in QGIS: load one or use “…” to pick one from disk."))
            self.preview.remove()   # layer deselected: the virtual preview layer is deleted
            return
        self.lbl_info.setText(detect.crs_label(d["path"]))
        if d["path"] != self._last_path:
            # new layer: settings restart from their default values
            self._last_path = d["path"]
            self._reset_settings(d["path"])
            self._update_name()
            if self.isVisible():
                self.preview.stop()   # start again from a clean preview layer
                self._live_sync()
        else:
            self._update_name()

    def reset_all(self):
        """“Reset” button: every setting returns to its default value (layer kept)."""
        d = self.current()
        if d is not None:
            self._reset_settings(d["path"])
            self._update_name()
            self._live_request()

    def _reset_settings(self, path):
        """Resets all settings (sliders, palette adapted to the DEM elevation range, output)."""
        for w in (self.sl_detail, self.sl_color, self.sl_bright, self.sl_sat, self.sl_contrast, self.sl_gamma,
                  self.sp_az, self.sp_alt, self.sp_spread, self.sp_z):
            w.reset()
        self.chk_invert.setChecked(False)
        self.out.setFilePath("")
        self.chk_open.setChecked(True)
        self.palette.reset()
        try:
            self.palette.set_range(*core.source_zrange(path))
        except core.RasterError as e:
            log.warning("Cannot read the elevation range of %s: %s" % (path, e))   # default palette range is kept

    # ------------------------------------------------------- live preview
    def _live_on(self):
        return self.chk_live.isChecked() and self.isVisible() and self.current() is not None

    def _live_sync(self, *_):
        if self._live_on():
            d = self.current()
            self.preview.start(d["path"], self.next_layer_name())
        else:
            self.preview.stop()

    def _live_request(self, *_):
        if self._live_on():
            self.preview.name = self.next_layer_name()
            self.preview.request()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._live_sync()
        self._update_download_active()

    def hideEvent(self, event):  # noqa: N802
        self.preview.stop()   # panel hidden / closed: the preview is deactivated
        super().hideEvent(event)
        self._update_download_active()

    def reject(self):
        """Close button: hides the panel."""
        if self.dock is not None:
            self.dock.hide()
        else:
            self.hide()

    def _on_level_changed(self, *_):
        self._update_name()

    def _on_mode_changed(self, *_):
        color = self.sl_color.value() > 0
        self.box_palette.setVisible(color)
        self._update_name()

    def next_layer_name(self):
        """Original layer name + “_shape0x” (x = next free number in the project)."""
        d = self.current()
        if d is None:
            return "relief"
        base = d["name"]
        pat = re.compile(r"^%s_shape(\d+)$" % re.escape(base))
        names = (lyr.name() for lyr in QgsProject.instance().mapLayers().values())
        used = [int(m.group(1)) for m in (pat.match(n) for n in names) if m]
        return "%s_shape%02d" % (base, (max(used) + 1) if used else 1)

    def _update_name(self):
        d = self.current()
        if d:
            self.preview.name = self.next_layer_name()

    def _update_run_state(self):
        busy = self._task is not None
        has_layer = self.current() is not None
        # without a selected layer, every setting is disabled
        for w in (self.chk_live, self.sl_color, self.sl_detail, self.box_palette, self.grp_color, self.adv,
                  self.out, self.chk_open, self.btn_reset):
            w.setEnabled(has_layer)
        self.btn_clear.setEnabled(has_layer and not busy)
        self.btn_run.setEnabled(has_layer and not busy)
        self.btn_cancel.setEnabled(busy)

    # ------------------------------------------------------------ parameters
    def build_params(self):
        p = core.params_for_detail(self.sl_detail.value() / 100.0)
        p.azimuth = self.sp_az.value()
        p.altitude = self.sp_alt.value()
        p.spread = self.sp_spread.value()
        p.z_factor = self.sp_z.value()
        p.color_mix = self.sl_color.value() / 100.0
        p.mode = "couleur" if p.color_mix > 0 else "gris"
        p.palette_stops = self.palette.stops()
        p.brightness = self.sl_bright.value()
        p.saturation = self.sl_sat.value()
        p.img_contrast = self.sl_contrast.value()
        p.gamma = self.sl_gamma.value()
        p.invert = self.chk_invert.isChecked()
        return p

    def output_path(self):
        path = self.out.filePath().strip()
        if path and not path.lower().endswith((".tif", ".tiff")):
            path += ".tif"
        return path or None

    # ------------------------------------------------------------ execution
    def _log(self, text):
        self.log.append(text)

    def _log_download(self, text):
        self.log_dl.append(text)

    def _current_log(self):
        return self.log_tabs.currentWidget()

    def run(self):
        d = self.current()
        if d is None or self._task is not None:
            return
        from .runner import start_relief_task

        out = self.output_path()
        if out and os.path.exists(out):
            answer = QMessageBox.question(
                self, "TopoShape", tr("The file “%s” already exists. Overwrite it?") % out,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        p = self.build_params()
        name = self.next_layer_name()
        self.chk_live.setChecked(False)   # the full computation replaces the preview layer
        self.bar.setValue(0)
        self.log.clear()
        self._log(tr("TopoShape algorithm: reveal relief"))
        self._log(tr("Input: %s") % d["path"])
        self._log(tr("Detail level: %d %% — color share: %d %%") % (
            round(self.sl_detail.value()), round(self.sl_color.value())))
        skip = ("band", "tile_size") if p.mode == "couleur" else (
            "band", "tile_size", "mode", "color_mix", "palette", "relief_gain", "tint", "hypso", "zmin", "zmax",
            "palette_stops")
        skip = skip + ("palette", "zmin", "zmax", "palette_stops")
        self._log(tr("Parameters: %s") % ", ".join(
            "%s=%s" % (k, v) for k, v in dataclasses.asdict(p).items() if k not in skip))
        self._log(tr("Output: %s") % (self.output_path() or tr("[temporary file]")))
        self._log(tr("Running…"))
        self.tabs.setCurrentWidget(self.log_page)
        self.log_tabs.setCurrentWidget(self.log)
        self._t0 = time.time()
        self._task = start_relief_task(
            self.iface, d["path"], p, self.output_path(), name, load=self.chk_open.isChecked(),
            on_progress=lambda v: self.bar.setValue(int(v)), on_done=self._finished)
        self._update_run_state()

    def export_legend(self):
        """Exports the elevation legend (color bar + graduation) as an image."""
        from .legend import render_legend_image

        d = self.current()
        default = "%s_%s.png" % (d["name"] if d else "relief", tr("legend"))
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export the legend"), default, "PNG (*.png);;JPEG (*.jpg *.jpeg)")
        if not path:
            return
        if not path.lower().endswith((".png", ".jpg", ".jpeg")):
            path += ".png"
        img = render_legend_image(self.palette.stops(), core.ReliefParams().hypso, title=tr("Elevation (m)"))
        if img.save(path):
            self.iface.messageBar().pushMessage("TopoShape", tr("Legend exported: %s") % path, duration=6)
        else:
            self.iface.messageBar().pushMessage("TopoShape", tr("Legend export failed."), level=_msg_level("Warning"))

    def save_log(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the log"), "toposhape_log.txt", tr("Text (*.txt)"))
        if path:
            with open(path, "w", encoding="utf8") as f:
                f.write(self._current_log().toPlainText())

    def cancel(self):
        if self._task is not None:
            self._task.cancel()

    def _finished(self, ok, message):
        self._task = None
        if ok:
            self.bar.setValue(100)
        self._log("%s (%.1f s)" % (message, time.time() - self._t0))
        self._update_run_state()
