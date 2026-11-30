# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Interface TopoShape : choix du MNT SRTM, niveau de detail, enregistrement."""

import os

from qgis.core import QgsProject, QgsRasterLayer
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout,
)

from . import detect

TOOLTIP_ROLE = 3  # Qt.ToolTipRole (meme valeur en Qt5 et Qt6)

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


class ReliefDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self._skipped = 0
        self.setWindowTitle("TopoShape — Révéler le relief SRTM")
        self.setMinimumWidth(560)
        self._build()
        self.refresh_layers()

    # ------------------------------------------------------------------ UI
    def _build(self):
        root = QVBoxLayout(self)

        box_in = QGroupBox("MNT SRTM")
        form_in = QFormLayout(box_in)
        row = QHBoxLayout()
        self.cmb = QComboBox()
        self.btn_browse = QPushButton("…")
        self.btn_browse.setToolTip("Choisir un raster SRTM sur le disque")
        self.btn_browse.setFixedWidth(36)
        row.addWidget(self.cmb, 1)
        row.addWidget(self.btn_browse)
        form_in.addRow("Couche raster", row)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        form_in.addRow("", self.lbl_info)
        root.addWidget(box_in)

        box_lvl = QGroupBox("Niveau de détail du relief")
        v = QVBoxLayout(box_lvl)
        self.cmb_level = QComboBox()
        for key, label in (("faible", "Faible"), ("moyen", "Moyen"), ("rugueux", "Rugueux")):
            self.cmb_level.addItem(label, key)
        self.cmb_level.setCurrentIndex(1)
        self.lbl_level = QLabel()
        self.lbl_level.setWordWrap(True)
        v.addWidget(self.cmb_level)
        v.addWidget(self.lbl_level)
        root.addWidget(box_lvl)

        box_out = QGroupBox("Sortie")
        form_out = QFormLayout(box_out)
        self.cmb_fmt = QComboBox()
        self.cmb_fmt.addItem("GeoTIFF")
        form_out.addRow("Format", self.cmb_fmt)
        self.out = QgsFileWidget()
        self.out.setStorageMode(_storage_save())
        self.out.setFilter("GeoTIFF (*.tif *.tiff)")
        self.out.setDialogTitle("Enregistrer le relief")
        self.out.lineEdit().setPlaceholderText("[Créer une couche temporaire]")
        form_out.addRow("Nom de fichier", self.out)
        self.txt_name = QLineEdit()
        form_out.addRow("Nom de la couche", self.txt_name)
        self.txt_crs = QLineEdit()
        self.txt_crs.setReadOnly(True)
        form_out.addRow("SCR", self.txt_crs)
        root.addWidget(box_out)

        hb = QHBoxLayout()
        hb.addStretch(1)
        self.btn_run = QPushButton("Exécuter")
        self.btn_run.setDefault(True)
        self.btn_close = QPushButton("Fermer")
        hb.addWidget(self.btn_run)
        hb.addWidget(self.btn_close)
        root.addLayout(hb)

        self.btn_browse.clicked.connect(self.browse)
        self.btn_close.clicked.connect(self.reject)
        self.btn_run.clicked.connect(self.run)
        self.cmb.currentIndexChanged.connect(self._on_source_changed)
        self.cmb_level.currentIndexChanged.connect(self._on_level_changed)
        self._on_level_changed()

    # ------------------------------------------------------------- sources
    def _add_item(self, text, path, name, disk):
        self.cmb.addItem(text, {"path": path, "name": name, "disk": disk})
        self.cmb.setItemData(self.cmb.count() - 1, path, TOOLTIP_ROLE)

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
            self._add_item(lyr.name(), path, lyr.name(), False)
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
            self, "Choisir un MNT SRTM", "", "Rasters (*.tif *.tiff *.hgt *.img *.vrt *.asc);;Tous les fichiers (*)")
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
        self.btn_run.setEnabled(d is not None)
        if d is None:
            self.txt_crs.setText("")
            self.lbl_info.setText("Aucun raster SRTM chargé dans QGIS. Chargez-en un ou utilisez « … » "
                                  "pour en choisir un sur le disque.")
            return
        extra = "\n(%d raster(s) non SRTM ignoré(s))" % self._skipped if self._skipped else ""
        self.lbl_info.setText(d["path"] + extra)
        self.txt_crs.setText(detect.crs_label(d["path"]))
        self._update_name()

    def _on_level_changed(self):
        self.lbl_level.setText(LEVEL_TEXT[self.cmb_level.currentData()])
        self._update_name()

    def _update_name(self):
        d = self.current()
        if d:
            self.txt_name.setText("%s_relief_%s" % (d["name"], self.cmb_level.currentData()))

    # ------------------------------------------------------------ execution
    def run(self):
        d = self.current()
        if d is None:
            return
        path_out = self.out.filePath().strip()
        if path_out and not path_out.lower().endswith((".tif", ".tiff")):
            path_out += ".tif"
        from .runner import start_relief_task
        start_relief_task(self.iface, d["path"], self.cmb_level.currentData(),
                          path_out or None, self.txt_name.text().strip() or "relief")
        self.accept()
