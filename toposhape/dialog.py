# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Interface TopoShape, construite sur le modele des fenetres Traitement de QGIS."""

import dataclasses
import os
import time

from qgis.core import QgsApplication, QgsIconUtils, QgsProject, QgsRasterLayer
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsFileWidget
from qgis.PyQt.QtCore import Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QDesktopServices, QIcon, QLinearGradient, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QProgressBar, QPushButton, QScrollArea, QSlider, QTabWidget, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from . import core, detect
from .preview import LivePreview

TOOLTIP_ROLE = 3  # Qt.ToolTipRole (meme valeur en Qt5 et Qt6)
HELP_URL = "https://github.com/majaes/TopoShape#readme"
ALG_ID = "toposhape:revealrelief"
ICON = os.path.join(os.path.dirname(__file__), "icon.svg")

LEVEL_TEXT = {
    "faible": "Relief doux : grandes formes, bruit SRTM atténué.",
    "moyen": "Équilibré : reliefs et vallées bien lisibles (recommandé).",
    "rugueux": "Micro-relief marqué : talwegs, rebords et textures très contrastés.",
}


def _storage_save():
    try:
        return QgsFileWidget.StorageMode.SaveFile
    except AttributeError:
        return QgsFileWidget.SaveFile


def _palette_icon(stops):
    """Pastille degradee illustrant une palette."""
    pm = QPixmap(64, 14)
    painter = QPainter(pm)
    grad = QLinearGradient(0, 0, 64, 0)
    for pos, (r, g, b) in stops:
        grad.setColorAt(pos, QColor(int(r * 255), int(g * 255), int(b * 255)))
    painter.fillRect(0, 0, 64, 14, QBrush(grad))
    painter.end()
    return QIcon(pm)


class LabeledSlider(QWidget):
    """Curseur horizontal avec valeur affichee a droite (ex. « 40° »), API proche d'un spinbox."""

    valueChanged = pyqtSignal(float)

    def __init__(self, lo, hi, value, decimals=1, step=1.0, suffix="", parent=None):
        super().__init__(parent)
        self._lo, self._step, self._dec, self._suffix = float(lo), float(step), decimals, suffix
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, int(round((hi - lo) / step)))
        self._label = QLabel()
        self._label.setMinimumWidth(56)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._slider, 1)
        lay.addWidget(self._label)
        self._slider.valueChanged.connect(self._changed)
        self.setValue(value)

    def _changed(self, i):
        v = self.value()
        self._label.setText("%.*f%s" % (self._dec, v, self._suffix))
        self.valueChanged.emit(v)

    def value(self):
        return round(self._lo + self._slider.value() * self._step, 6)

    def setValue(self, v):
        self._slider.setValue(int(round((float(v) - self._lo) / self._step)))
        self._label.setText("%.*f%s" % (self._dec, self.value(), self._suffix))


class LevelSlider(QWidget):
    """Curseur a positions discretes (Faible / Moyen / Rugueux) ; API proche d'un QComboBox."""

    currentIndexChanged = pyqtSignal(int)

    def __init__(self, items, index=0, parent=None):
        super().__init__(parent)
        self._items = list(items)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, len(self._items) - 1)
        self._slider.setPageStep(1)
        self._slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self._slider.setTickInterval(1)
        self._label = QLabel()
        self._label.setMinimumWidth(70)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._slider, 1)
        lay.addWidget(self._label)
        self._slider.valueChanged.connect(self._changed)
        self.setCurrentIndex(index)

    def _changed(self, i):
        self._label.setText(self._items[i][1])
        self.currentIndexChanged.emit(i)

    def currentIndex(self):
        return self._slider.value()

    def currentData(self):
        return self._items[self._slider.value()][0]

    def currentText(self):
        return self._items[self._slider.value()][1]

    def setCurrentIndex(self, i):
        self._slider.setValue(i)
        self._label.setText(self._items[self._slider.value()][1])


def _spin(lo, hi, value, decimals=1, step=1.0):
    w = QgsDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setValue(value)
    return w


class ReliefDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self._skipped = 0
        self._task = None
        self._t0 = 0.0
        self.setWindowTitle("TopoShape - Révéler le relief")
        self.setWindowIcon(QIcon(ICON))
        self.setMinimumSize(640, 560)
        self.preview = LivePreview(iface, self)
        self._build()
        self.refresh_layers()

    # ------------------------------------------------------------------ UI
    def _label(self, text, layout):
        lbl = QLabel(text)
        layout.addWidget(lbl)
        return lbl

    def _build(self):
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- onglet Parametres (zone defilante, libelle au-dessus de chaque champ)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)
        v = QVBoxLayout(page)

        self._label("Couche en entrée (MNT SRTM)", v)
        row = QHBoxLayout()
        self.cmb = QComboBox()
        self.btn_browse = QToolButton()
        self.btn_browse.setText("…")
        self.btn_browse.setToolTip("Sélectionner un raster SRTM sur le disque…")
        row.addWidget(self.cmb, 1)
        row.addWidget(self.btn_browse)
        v.addLayout(row)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setEnabled(False)
        v.addWidget(self.lbl_info)

        self._label("Niveau de détail du relief", v)
        self.cmb_level = LevelSlider((("faible", "Faible"), ("moyen", "Moyen"), ("rugueux", "Rugueux")), 1)
        v.addWidget(self.cmb_level)
        self.lbl_level = QLabel()
        self.lbl_level.setWordWrap(True)
        self.lbl_level.setEnabled(False)
        v.addWidget(self.lbl_level)

        self.chk_live = QCheckBox("Aperçu en temps réel (zone visible de la carte)")
        self.chk_live.setToolTip("Recalcule automatiquement la couche d'aperçu à chaque changement de réglage "
                                 "et à chaque déplacement ou zoom de la carte. « Exécuter » calcule l'image complète.")
        self.chk_live.setChecked(True)
        v.addWidget(self.chk_live)

        self._label("Mode de rendu", v)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Relief (niveaux de gris)", "gris")
        self.cmb_mode.addItem("Couleur (altitude + relief)", "couleur")
        v.addWidget(self.cmb_mode)

        # ---- reglages couleur (visibles uniquement en mode couleur)
        self.grp_color = QgsCollapsibleGroupBox("Réglages couleur")
        cv = QVBoxLayout(self.grp_color)
        self._label("Palette d'altitude", cv)
        self.cmb_pal = QComboBox()
        for key, (label, stops) in core.PALETTES.items():
            self.cmb_pal.addItem(_palette_icon(stops), label, key)
        cv.addWidget(self.cmb_pal)
        self.sp_gain = LabeledSlider(0.0, 2.0, 0.8, 2, 0.05)
        self.sp_tint = LabeledSlider(0.0, 1.0, 0.6, 2, 0.05)
        self.sp_hypso = LabeledSlider(0.0, 1.0, 0.85, 2, 0.05)
        for text, w in (("Intensité du relief", self.sp_gain),
                        ("Teinte chaude (éclairé) / froide (ombre)", self.sp_tint),
                        ("Intensité de la couleur d'altitude", self.sp_hypso)):
            self._label(text, cv)
            cv.addWidget(w)
        self.chk_zauto = QCheckBox("Intervalle d'altitudes automatique (percentiles 1-99 %)")
        self.chk_zauto.setChecked(True)
        cv.addWidget(self.chk_zauto)
        self.sp_zmin = _spin(-500, 9000, 0, 0, 10)
        self.sp_zmax = _spin(-500, 9000, 1000, 0, 10)
        self.lbl_zmin = self._label("Altitude minimale de la palette (m)", cv)
        cv.addWidget(self.sp_zmin)
        self.lbl_zmax = self._label("Altitude maximale de la palette (m)", cv)
        cv.addWidget(self.sp_zmax)
        v.addWidget(self.grp_color)

        # ---- parametres avances (repliables, comme dans QGIS)
        self.adv = QgsCollapsibleGroupBox("Paramètres avancés")
        self.adv.setCollapsed(True)
        av = QVBoxLayout(self.adv)
        self.sp_az = LabeledSlider(0, 360, 315, 0, 1, "°")
        self.sp_alt = LabeledSlider(5, 85, 40, 0, 1, "°")
        self.sp_spread = LabeledSlider(0, 180, 90, 0, 1, "°")
        self.sp_z = LabeledSlider(0.1, 20, 1.0, 1, 0.1, " ×")
        self.sp_smooth = LabeledSlider(0, 10, 0, 1, 0.5, " px")
        for text, w in (("Orientation de l'éclairage (°)", self.sp_az),
                        ("Altitude de l'éclairage (°)", self.sp_alt),
                        ("Dispersion de l'éclairage (°, 0 = ombrage classique)", self.sp_spread),
                        ("Facteur Z (exagération verticale)", self.sp_z),
                        ("Lissage préalable (pixels, 0 = aucun)", self.sp_smooth)):
            self._label(text, av)
            av.addWidget(w)
        v.addWidget(self.adv)

        # ---- sortie
        self._label("Relief révélé", v)
        self.out = QgsFileWidget()
        self.out.setStorageMode(_storage_save())
        self.out.setFilter("GeoTIFF (*.tif *.tiff)")
        self.out.setDialogTitle("Enregistrer le relief")
        self.out.lineEdit().setPlaceholderText("[Enregistrer dans un fichier temporaire]")
        v.addWidget(self.out)
        self._label("Nom de la couche", v)
        self.txt_name = QLineEdit()
        v.addWidget(self.txt_name)
        self.chk_open = QCheckBox("Ouvrir le fichier en sortie après l'exécution de l'algorithme")
        self.chk_open.setChecked(True)
        v.addWidget(self.chk_open)
        v.addStretch(1)
        self.tabs.addTab(scroll, "Paramètres")

        # ---- onglet Journal
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.tabs.addTab(self.log, "Journal")

        # ---- progression + boutons
        pr = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.btn_cancel = QPushButton("Annuler")
        self.btn_cancel.setEnabled(False)
        pr.addWidget(self.bar, 1)
        pr.addWidget(self.btn_cancel)
        root.addLayout(pr)

        hb = QHBoxLayout()
        self.btn_adv = QPushButton("Avancé")
        menu = QMenu(self.btn_adv)
        menu.addAction("Copier en tant que commande Python", self.copy_python)
        menu.addAction("Ouvrir dans la boîte à outils Traitement", self.open_in_processing)
        self.btn_adv.setMenu(menu)
        self.btn_run = QPushButton("Exécuter")
        self.btn_run.setDefault(True)
        self.btn_close = QPushButton("Fermer")
        self.btn_help = QPushButton("Aide")
        hb.addWidget(self.btn_adv)
        hb.addStretch(1)
        for b in (self.btn_run, self.btn_close, self.btn_help):
            hb.addWidget(b)
        root.addLayout(hb)

        self.btn_browse.clicked.connect(self.browse)
        self.btn_close.clicked.connect(self.reject)
        self.btn_run.clicked.connect(self.run)
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_help.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(HELP_URL)))
        self.cmb.currentIndexChanged.connect(self._on_source_changed)
        self.cmb_level.currentIndexChanged.connect(self._on_level_changed)
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        # --- apercu en temps reel : tout changement de reglage relance le calcul
        self.chk_live.toggled.connect(self._live_sync)
        for sig in (self.cmb_level.currentIndexChanged, self.cmb_mode.currentIndexChanged,
                    self.cmb_pal.currentIndexChanged, self.chk_zauto.toggled,
                    self.sp_az.valueChanged, self.sp_alt.valueChanged, self.sp_spread.valueChanged,
                    self.sp_z.valueChanged, self.sp_smooth.valueChanged, self.sp_gain.valueChanged,
                    self.sp_tint.valueChanged, self.sp_hypso.valueChanged,
                    self.sp_zmin.valueChanged, self.sp_zmax.valueChanged):
            sig.connect(self._live_request)
        self.chk_zauto.toggled.connect(self._on_mode_changed)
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
        """Liste uniquement les rasters SRTM charges dans QGIS (+ fichiers choisis sur disque)."""
        disk = [self.cmb.itemData(i) for i in range(self.cmb.count()) if self.cmb.itemData(i)["disk"]]
        current = self.current()
        self.cmb.blockSignals(True)
        self.cmb.clear()
        active = self.iface.activeLayer()
        active_id = active.id() if active is not None else None
        sel, skipped = -1, 0
        for lyr in QgsProject.instance().mapLayers().values():
            if not (isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal"):
                continue
            path = lyr.source().split("|")[0]
            if not detect.check_srtm(path)[0]:
                skipped += 1
                continue
            crs = lyr.crs().authid()
            self._add_item("%s [%s]" % (lyr.name(), crs) if crs else lyr.name(),
                           path, lyr.name(), False, QgsIconUtils.iconForLayer(lyr))
            if lyr.id() == active_id:
                sel = self.cmb.count() - 1
        for d in disk:
            self._add_item(d["name"] + "  (disque)", d["path"], d["name"], True)
        if sel < 0 and current:
            for i in range(self.cmb.count()):
                if self.cmb.itemData(i)["path"] == current["path"]:
                    sel = i
        if self.cmb.count():
            self.cmb.setCurrentIndex(sel if sel >= 0 else 0)
        self.cmb.blockSignals(False)
        self._skipped = skipped
        self._on_source_changed()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner un MNT SRTM", "",
            "Rasters (*.tif *.tiff *.hgt *.img *.vrt *.asc);;Tous les fichiers (*)")
        if not path:
            return
        ok, why = detect.check_srtm(path)
        if not ok:
            self.lbl_info.setText("⚠ « %s » n'est pas reconnu comme un MNT SRTM : %s." % (os.path.basename(path), why))
            return
        for i in range(self.cmb.count()):
            if os.path.normcase(self.cmb.itemData(i)["path"]) == os.path.normcase(path):
                self.cmb.setCurrentIndex(i)
                return
        name = os.path.splitext(os.path.basename(path))[0]
        self._add_item(name + "  (disque)", path, name, True)
        self.cmb.setCurrentIndex(self.cmb.count() - 1)

    def current(self):
        return self.cmb.currentData() if self.cmb.count() else None

    def _on_source_changed(self):
        d = self.current()
        self._update_run_state()
        if d is None:
            self.lbl_info.setText("Aucun raster SRTM chargé dans QGIS : chargez-en un ou utilisez « … » "
                                  "pour en sélectionner un sur le disque.")
            return
        extra = " — %d raster(s) non SRTM ignoré(s)" % self._skipped if self._skipped else ""
        self.lbl_info.setText(detect.crs_label(d["path"]) + extra)
        self._update_name()
        if self.isVisible():
            self.preview.stop()   # change de MNT : on repart d'une couche d'apercu propre
            self._live_sync()

    # ------------------------------------------------------- apercu temps reel
    def _live_on(self):
        return self.chk_live.isChecked() and self.isVisible() and self.current() is not None

    def _live_sync(self, *_):
        if self._live_on():
            d = self.current()
            self.preview.start(d["path"], self.txt_name.text().strip() or d["name"])
        else:
            self.preview.stop()

    def _live_request(self, *_):
        if self._live_on():
            self.preview.request()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._live_sync()

    def done(self, result):
        self.preview.stop()
        super().done(result)

    def _on_level_changed(self):
        level = self.cmb_level.currentData()
        self.lbl_level.setText(LEVEL_TEXT[level])
        p = core.params_for_level(level)
        self.sp_az.setValue(p.azimuth)
        self.sp_alt.setValue(p.altitude)
        self.sp_spread.setValue(p.spread)
        self.sp_z.setValue(p.z_factor)
        self.sp_smooth.setValue(p.smooth)
        self._update_name()

    def _on_mode_changed(self, *_):
        color = self.cmb_mode.currentData() == "couleur"
        self.grp_color.setVisible(color)
        manual = not self.chk_zauto.isChecked()
        for w in (self.sp_zmin, self.sp_zmax, self.lbl_zmin, self.lbl_zmax):
            w.setVisible(manual)
        self._update_name()

    def _update_name(self):
        d = self.current()
        if d:
            kind = "couleur" if self.cmb_mode.currentData() == "couleur" else "relief"
            self.txt_name.setText("%s_%s_%s" % (d["name"], kind, self.cmb_level.currentData()))

    def _update_run_state(self):
        busy = self._task is not None
        self.btn_run.setEnabled(self.current() is not None and not busy)
        self.btn_cancel.setEnabled(busy)

    # ------------------------------------------------------------ parametres
    def build_params(self):
        p = core.params_for_level(self.cmb_level.currentData())
        p.azimuth = self.sp_az.value()
        p.altitude = self.sp_alt.value()
        p.spread = self.sp_spread.value()
        p.z_factor = self.sp_z.value()
        p.smooth = self.sp_smooth.value()
        p.mode = self.cmb_mode.currentData()
        p.palette = self.cmb_pal.currentData()
        p.relief_gain = self.sp_gain.value()
        p.tint = self.sp_tint.value()
        p.hypso = self.sp_hypso.value()
        if not self.chk_zauto.isChecked():
            p.zmin, p.zmax = self.sp_zmin.value(), max(self.sp_zmax.value(), self.sp_zmin.value() + 1)
        return p

    def output_path(self):
        path = self.out.filePath().strip()
        if path and not path.lower().endswith((".tif", ".tiff")):
            path += ".tif"
        return path or None

    def python_command(self):
        p, d = self.build_params(), self.current()
        out = self.output_path()
        return ("import processing\nprocessing.run(\"%s\", {\n"
                "    'INPUT': %r, 'BAND': 1,\n"
                "    'AZIMUTH': %s, 'ALTITUDE': %s, 'SPREAD': %s,\n"
                "    'LOCAL_MIX': %s, 'DETAIL_RADIUS': %s, 'ZFACTOR': %s,\n"
                "    'SMOOTH': %s, 'CONTRAST': %s,\n"
                "    'MODE': %d, 'PALETTE': %d, 'RELIEF_GAIN': %s, 'TINT': %s, 'HYPSO': %s,\n"
                "    'OUTPUT': %r})" % (
                    ALG_ID, d["path"] if d else "", p.azimuth, p.altitude, p.spread, p.local_mix,
                    p.detail_radius, p.z_factor, p.smooth, p.contrast,
                    int(p.mode == "couleur"), list(core.PALETTES).index(p.palette),
                    p.relief_gain, p.tint, p.hypso, out or "TEMPORARY_OUTPUT"))

    def copy_python(self):
        QgsApplication.clipboard().setText(self.python_command())
        self.iface.messageBar().pushMessage("TopoShape", "Commande Python copiée dans le presse-papiers.", duration=4)

    def open_in_processing(self):
        import processing

        d = self.current()
        p = self.build_params()
        params = {"AZIMUTH": p.azimuth, "ALTITUDE": p.altitude, "SPREAD": p.spread, "LOCAL_MIX": p.local_mix,
                  "DETAIL_RADIUS": p.detail_radius, "ZFACTOR": p.z_factor, "SMOOTH": p.smooth,
                  "CONTRAST": p.contrast, "MODE": int(p.mode == "couleur"),
                  "PALETTE": list(core.PALETTES).index(p.palette), "RELIEF_GAIN": p.relief_gain,
                  "TINT": p.tint, "HYPSO": p.hypso}
        if d:
            params["INPUT"] = d["path"]
        dlg = processing.createAlgorithmDialog(ALG_ID, params)
        if dlg is None:
            return
        dlg.setWindowIcon(QIcon(ICON))
        self._proc_dialog = dlg  # reference
        dlg.show()

    # ------------------------------------------------------------ execution
    def _log(self, text):
        self.log.append(text)

    def run(self):
        d = self.current()
        if d is None or self._task is not None:
            return
        from .runner import start_relief_task

        p = self.build_params()
        name = self.txt_name.text().strip() or "relief"
        self.chk_live.setChecked(False)   # le calcul complet remplace la couche d'aperçu
        self.bar.setValue(0)
        self.log.clear()
        self._log("Algorithme TopoShape : Révéler le relief")
        self._log("Entrée : %s" % d["path"])
        self._log("Niveau : %s — mode : %s" % (self.cmb_level.currentText(), self.cmb_mode.currentText()))
        skip = ("band", "tile_size") if p.mode == "couleur" else (
            "band", "tile_size", "mode", "palette", "relief_gain", "tint", "hypso", "zmin", "zmax")
        self._log("Paramètres : %s" % ", ".join("%s=%s" % (k, v) for k, v in dataclasses.asdict(p).items()
                                                 if k not in skip))
        self._log("Sortie : %s" % (self.output_path() or "[fichier temporaire]"))
        self._log("Exécution en cours…")
        self.tabs.setCurrentIndex(1)
        self._t0 = time.time()
        self._task = start_relief_task(
            self.iface, d["path"], p, self.output_path(), name, load=self.chk_open.isChecked(),
            on_progress=lambda v: self.bar.setValue(int(v)), on_done=self._finished)
        self._update_run_state()

    def cancel(self):
        if self._task is not None:
            self._task.cancel()

    def _finished(self, ok, message):
        self._task = None
        if ok:
            self.bar.setValue(100)
        self._log("%s (%.1f s)" % (message, time.time() - self._t0))
        self._update_run_state()
