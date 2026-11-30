# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Interface TopoShape, construite sur le modele des fenetres Traitement de QGIS."""

import dataclasses
import os
import time

from qgis.core import QgsApplication, QgsIconUtils, QgsProject, QgsRasterLayer
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsFileWidget
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QProgressBar, QPushButton, QScrollArea, QTabWidget, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from . import core, detect

TOOLTIP_ROLE = 3  # Qt.ToolTipRole (meme valeur en Qt5 et Qt6)
HELP_URL = "https://github.com/majaes/TopoShape#readme"
ALG_ID = "toposhape:revealrelief"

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
        self.setWindowTitle("TopoShape - Révéler le relief SRTM")
        self.setMinimumSize(640, 560)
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
        self.cmb_level = QComboBox()
        for key, label in (("faible", "Faible"), ("moyen", "Moyen"), ("rugueux", "Rugueux")):
            self.cmb_level.addItem(label, key)
        self.cmb_level.setCurrentIndex(1)
        v.addWidget(self.cmb_level)
        self.lbl_level = QLabel()
        self.lbl_level.setWordWrap(True)
        self.lbl_level.setEnabled(False)
        v.addWidget(self.lbl_level)

        # ---- parametres avances (repliables, comme dans QGIS)
        self.adv = QgsCollapsibleGroupBox("Paramètres avancés")
        self.adv.setCollapsed(True)
        av = QVBoxLayout(self.adv)
        self.sp_az = _spin(0, 360, 315, 1)
        self.sp_alt = _spin(5, 85, 40, 1)
        self.sp_spread = _spin(0, 180, 90, 1)
        self.sp_z = _spin(0.1, 50, 1.0, 2, 0.1)
        self.sp_smooth = _spin(0, 10, 0, 1, 0.5)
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
        self._on_level_changed()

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

    def _update_name(self):
        d = self.current()
        if d:
            self.txt_name.setText("%s_relief_%s" % (d["name"], self.cmb_level.currentData()))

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
                "    'OUTPUT': %r})" % (
                    ALG_ID, d["path"] if d else "", p.azimuth, p.altitude, p.spread, p.local_mix,
                    p.detail_radius, p.z_factor, p.smooth, p.contrast, out or "TEMPORARY_OUTPUT"))

    def copy_python(self):
        QgsApplication.clipboard().setText(self.python_command())
        self.iface.messageBar().pushMessage("TopoShape", "Commande Python copiée dans le presse-papiers.", duration=4)

    def open_in_processing(self):
        import processing

        d = self.current()
        p = self.build_params()
        params = {"AZIMUTH": p.azimuth, "ALTITUDE": p.altitude, "SPREAD": p.spread, "LOCAL_MIX": p.local_mix,
                  "DETAIL_RADIUS": p.detail_radius, "ZFACTOR": p.z_factor, "SMOOTH": p.smooth,
                  "CONTRAST": p.contrast}
        if d:
            params["INPUT"] = d["path"]
        processing.execAlgorithmDialog(ALG_ID, params)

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
        self.bar.setValue(0)
        self.log.clear()
        self._log("Algorithme TopoShape : Révéler le relief (SRTM)")
        self._log("Entrée : %s" % d["path"])
        self._log("Niveau : %s" % self.cmb_level.currentText())
        self._log("Paramètres : %s" % ", ".join("%s=%s" % (k, v) for k, v in dataclasses.asdict(p).items()
                                                 if k not in ("band", "tile_size")))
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
