# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Interface TopoShape, construite sur le modele des fenetres Traitement de QGIS."""

import dataclasses
import json
import os
import re
import time

from qgis.core import Qgis, QgsApplication, QgsIconUtils, QgsProject, QgsRasterLayer
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsFileWidget
from qgis.PyQt.QtCore import Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QDesktopServices, QIcon, QLinearGradient, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QProgressBar, QPushButton, QScrollArea, QSlider, QTabWidget, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from . import core, detect
from .palette_widget import PaletteEditor, _icon_button
from .preview import LivePreview

PLACEHOLDER = "Sélectionner une couche SRTM…"

TOOLTIP_ROLE = 3  # Qt.ToolTipRole (meme valeur en Qt5 et Qt6)
ALG_ID = "toposhape:revealrelief"
ICON = os.path.join(os.path.dirname(__file__), "icon.svg")

def _msg_level(name):
    try:
        return getattr(Qgis.MessageLevel, name)
    except AttributeError:
        return getattr(Qgis, name)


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
    """Curseur + champ numerique (saisie directe ou fleches haut/bas) + bouton de reinitialisation.
    Le champ est l'element de reference : il accepte des valeurs plus fines que le pas du curseur."""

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
        self._spin.setKeyboardTracking(False)       # la saisie est prise en compte a la validation
        self._spin.setShowClearButton(False)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._spin.setMinimumWidth(82)
        self._reset = QToolButton()
        self._reset.setAutoRaise(True)
        self._reset.setIcon(QgsApplication.getThemeIcon("/mActionUndo.svg"))
        self._reset.setToolTip("Réinitialiser à la valeur par défaut")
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
        self._spin.setValue(float(v))     # declenche _from_spin si la valeur change
        self._sync_slider()
        self._refresh()

    def reset(self):
        self.setValue(self._default)


def _spin(lo, hi, value, decimals=1, step=1.0):
    w = QgsDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setValue(value)
    return w


class ReliefDialog(QWidget):
    """Panneau TopoShape, heberge dans un QgsDockWidget ancre a droite de la fenetre QGIS."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.dock = None   # renseigne par le plugin
        self.iface = iface
        self._last_path = None
        self._task = None
        self._t0 = 0.0
        self.setWindowTitle("TopoShape - Révéler le relief")
        self.setWindowIcon(QIcon(ICON))
        self.setMinimumWidth(360)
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
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        scroll.setWidget(page)
        v = QVBoxLayout(page)

        self._label("Couche en entrée (MNT SRTM)", v)
        row = QHBoxLayout()
        self.cmb = QComboBox()
        self.btn_browse = QToolButton()
        self.btn_browse.setText("…")
        self.btn_browse.setToolTip("Sélectionner un raster SRTM sur le disque…")
        self.btn_clear = _icon_button(["/mIconClearText.svg", "/mActionDeleteSelected.svg"], "✕",
                                      "Retirer la sélection du raster")
        self.btn_clear.clicked.connect(lambda: self.cmb.setCurrentIndex(0))
        row.addWidget(self.cmb, 1)
        row.addWidget(self.btn_clear)
        row.addWidget(self.btn_browse)
        v.addLayout(row)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setEnabled(False)
        v.addWidget(self.lbl_info)

        self.chk_live = QCheckBox("Aperçu en temps réel (zone visible de la carte)")
        self.chk_live.setToolTip("Recalcule automatiquement la couche d'aperçu à chaque changement de réglage "
                                 "et à chaque déplacement ou zoom de la carte. « Exécuter » calcule l'image complète.")
        self.chk_live.setChecked(True)
        v.addWidget(self.chk_live)

        self._label("Niveau de détail du relief", v)
        self.sl_detail = LabeledSlider(0, 100, 0, 0, 1, " %")
        v.addWidget(self.sl_detail)

        self._label("Mode de rendu (relief gris → couleur)", v)
        self.sl_color = LabeledSlider(0, 100, 0, 0, 1, " %")
        self.sl_color.setToolTip("0 % : relief en niveaux de gris — 100 % : couleur pleine (altitude + relief)")
        v.addWidget(self.sl_color)

        # ---- palette d'altitude : se deroule sous les curseurs quand la part de couleur > 0
        self.box_palette = QWidget()
        pv = QVBoxLayout(self.box_palette)
        pv.setContentsMargins(0, 0, 0, 0)
        self._label("Palette d'altitude", pv)
        self.palette = PaletteEditor()
        pv.addWidget(self.palette)
        self.btn_legend = QPushButton("Exporter la légende (image)…")
        self.btn_legend.setToolTip("Enregistre la barre de couleurs d'altitude en image PNG ou JPEG")
        self.btn_legend.clicked.connect(self.export_legend)
        pv.addWidget(self.btn_legend)
        v.addWidget(self.box_palette)

        # ---- definition du relief (repliee par defaut)
        self.adv = QgsCollapsibleGroupBox("Définition du relief")
        self.adv.setObjectName("topo_definition_relief")
        self.adv.setSaveCollapsedState(False)   # evite que les groupes se partagent un etat memorise
        av = QVBoxLayout(self.adv)
        self.sp_z = LabeledSlider(0.1, 20, 1.0, 2, 0.1, " ×", 0.01)
        self.sp_az = LabeledSlider(0, 360, 315, 0, 1, "°")
        self.sp_alt = LabeledSlider(5, 85, 40, 0, 1, "°")
        self.sp_spread = LabeledSlider(0, 180, 90, 0, 1, "°")
        for text, w in (("Facteur Z (exagération verticale)", self.sp_z),
                        ("Orientation de l'éclairage (°)", self.sp_az),
                        ("Altitude de l'éclairage (°)", self.sp_alt),
                        ("Dispersion de l'éclairage (°, 0 = ombrage classique)", self.sp_spread)):
            self._label(text, av)
            av.addWidget(w)
        v.addWidget(self.adv)

        # ---- reglages d'image (luminosite, saturation, contraste, gamma, inversion) ; repliee par defaut
        self.grp_color = QgsCollapsibleGroupBox("Réglages de l'image")
        self.grp_color.setObjectName("topo_reglages_image")
        self.grp_color.setSaveCollapsedState(False)
        cv = QFormLayout(self.grp_color)
        self.sl_bright = LabeledSlider(-100, 100, 0, 0, 1)
        self.sl_sat = LabeledSlider(-100, 100, 0, 0, 1)
        self.sl_contrast = LabeledSlider(-100, 100, 0, 0, 1)
        self.sl_gamma = LabeledSlider(0.1, 10.0, 1.0, 2, 0.1, "", 0.01)
        for text, w in (("Luminosité", self.sl_bright), ("Saturation", self.sl_sat),
                        ("Contraste", self.sl_contrast), ("Gamma", self.sl_gamma)):
            cv.addRow(text, w)
        self.chk_invert = QCheckBox("inverser les couleurs")
        cv.addRow("", self.chk_invert)
        v.addWidget(self.grp_color)
        self.adv.setCollapsed(True)
        self.grp_color.setCollapsed(True)

        # ---- sortie
        self._label("Relief révélé", v)
        self.out = QgsFileWidget()
        self.out.setStorageMode(_storage_save())
        self.out.setFilter("GeoTIFF (*.tif *.tiff)")
        self.out.setDialogTitle("Enregistrer le relief")
        self.out.lineEdit().setPlaceholderText("[Enregistrer dans un fichier temporaire]")
        v.addWidget(self.out)
        self.chk_open = QCheckBox("Ouvrir le fichier en sortie après l'exécution")
        self.chk_open.setChecked(True)
        v.addWidget(self.chk_open)
        v.addStretch(1)
        self.tabs.addTab(scroll, "Paramètres")

        # ---- onglet Journal
        page_log = QWidget()
        lv = QVBoxLayout(page_log)
        lv.setContentsMargins(0, 0, 0, 0)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        lv.addWidget(self.log, 1)
        tb = QHBoxLayout()
        tb.addStretch(1)
        self.btn_log_save = _icon_button(["/mActionFileSave.svg"], "💾", "Enregistrer le journal dans un fichier")
        self.btn_log_copy = _icon_button(["/mActionEditCopy.svg"], "⧉", "Copier le journal dans le presse-papiers")
        self.btn_log_clear = _icon_button(["/console/iconClearConsole.svg", "/mActionDeleteSelected.svg"], "✖",
                                          "Effacer le journal")
        for b in (self.btn_log_save, self.btn_log_copy, self.btn_log_clear):
            b.setAutoRaise(True)
            tb.addWidget(b)
        lv.addLayout(tb)
        self.tabs.addTab(page_log, "Journal")
        self.btn_log_save.clicked.connect(self.save_log)
        self.btn_log_copy.clicked.connect(lambda: QgsApplication.clipboard().setText(self.log.toPlainText()))
        self.btn_log_clear.clicked.connect(self.log.clear)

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
        self.btn_run = QPushButton("Exécuter")
        self.btn_run.setDefault(True)
        self.btn_close = QPushButton("Fermer")
        self.btn_reset = QPushButton("Réinitialiser")
        self.btn_reset.setToolTip("Remet tous les réglages à leurs valeurs par défaut")
        self.btn_reset.clicked.connect(self.reset_all)
        hb.addWidget(self.btn_reset)
        hb.addStretch(1)
        for b in (self.btn_run, self.btn_close):
            hb.addWidget(b)
        root.addLayout(hb)

        self.btn_browse.clicked.connect(self.browse)
        self.btn_close.clicked.connect(self.reject)
        self.btn_run.clicked.connect(self.run)
        self.btn_cancel.clicked.connect(self.cancel)
        self.cmb.currentIndexChanged.connect(self._on_source_changed)
        self.sl_detail.valueChanged.connect(self._on_level_changed)
        self.sl_color.valueChanged.connect(self._on_mode_changed)
        # --- apercu en temps reel : tout changement de reglage relance le calcul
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
        """Liste uniquement les rasters SRTM charges dans QGIS (+ fichiers choisis sur disque)."""
        entries = [self.cmb.itemData(i) for i in range(self.cmb.count()) if self.cmb.itemData(i)]
        disk = [d for d in entries if d["disk"]]
        current = self.current()
        self.cmb.blockSignals(True)
        self.cmb.clear()
        self.cmb.addItem(PLACEHOLDER, None)   # le panneau s'ouvre sans couche preselectionnee
        sel = 0
        for lyr in QgsProject.instance().mapLayers().values():
            if not (isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal"):
                continue
            path = lyr.source().split("|")[0]
            if not detect.check_srtm(path)[0]:
                continue
            crs = lyr.crs().authid()
            self._add_item("%s [%s]" % (lyr.name(), crs) if crs else lyr.name(),
                           path, lyr.name(), False, QgsIconUtils.iconForLayer(lyr))
        for d in disk:
            self._add_item(d["name"] + "  (disque)", d["path"], d["name"], True)
        if current:   # on conserve la selection de l'utilisateur si elle existe encore
            for i in range(1, self.cmb.count()):
                if self.cmb.itemData(i)["path"] == current["path"]:
                    sel = i
        self.cmb.setCurrentIndex(sel)
        self.cmb.blockSignals(False)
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
        for i in range(1, self.cmb.count()):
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
            self._last_path = None
            self.lbl_info.setText("" if self.cmb.count() > 1 else
                                  "Aucun raster SRTM chargé dans QGIS : chargez-en un ou utilisez « … » "
                                  "pour en sélectionner un sur le disque.")
            self.preview.remove()   # couche deselectionnee : la couche virtuelle d'apercu est supprimee
            return
        self.lbl_info.setText(detect.crs_label(d["path"]))
        if d["path"] != self._last_path:
            # nouvelle couche : les reglages repartent des valeurs par defaut
            self._last_path = d["path"]
            self._reset_settings(d["path"])
            self._update_name()
            if self.isVisible():
                self.preview.stop()   # on repart d'une couche d'apercu propre
                self._live_sync()
        else:
            self._update_name()

    def reset_all(self):
        """Bouton « Réinitialiser » : tous les réglages reviennent aux valeurs par défaut (couche conservée)."""
        d = self.current()
        if d is not None:
            self._reset_settings(d["path"])
            self._update_name()
            self._live_request()

    def _reset_settings(self, path):
        """Reinitialise tous les reglages (curseurs, palette adaptee a la plage d'altitudes du MNT, sortie)."""
        for w in (self.sl_detail, self.sl_color, self.sl_bright, self.sl_sat, self.sl_contrast, self.sl_gamma,
                  self.sp_az, self.sp_alt, self.sp_spread, self.sp_z):
            w.reset()
        self.chk_invert.setChecked(False)
        self.out.setFilePath("")
        self.chk_open.setChecked(True)
        self.palette.reset()
        try:
            from osgeo import gdal

            ds = gdal.Open(path)
            b = ds.GetRasterBand(1)
            self.palette.set_range(*core.auto_z_range(b, ds.RasterXSize, ds.RasterYSize, b.GetNoDataValue()))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------- apercu temps reel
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
            d = self.current()
            self.preview.name = self.next_layer_name()
            self.preview.request()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._live_sync()

    def hideEvent(self, event):  # noqa: N802
        self.preview.stop()   # panneau masque / ferme : l'apercu est desactive
        super().hideEvent(event)

    def reject(self):
        """Bouton Fermer : masque le panneau."""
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
        """Nom d'origine de la couche + « _shape0x » (x = prochain numero libre dans le projet)."""
        d = self.current()
        if d is None:
            return "relief"
        base = d["name"]
        pat = re.compile(r"^%s_shape(\d+)$" % re.escape(base))
        used = [int(m.group(1)) for m in (pat.match(l.name()) for l in QgsProject.instance().mapLayers().values()) if m]
        return "%s_shape%02d" % (base, (max(used) + 1) if used else 1)

    def _update_name(self):
        d = self.current()
        if d:
            self.preview.name = self.next_layer_name()

    def _update_run_state(self):
        busy = self._task is not None
        has_layer = self.current() is not None
        # sans couche selectionnee, tous les reglages sont inactifs
        for w in (self.chk_live, self.sl_color, self.sl_detail, self.box_palette, self.grp_color, self.adv,
                  self.out, self.chk_open, self.btn_reset):
            w.setEnabled(has_layer)
        self.btn_clear.setEnabled(has_layer and not busy)
        self.btn_run.setEnabled(has_layer and not busy)
        self.btn_cancel.setEnabled(busy)

    # ------------------------------------------------------------ parametres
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

    def run(self):
        d = self.current()
        if d is None or self._task is not None:
            return
        from .runner import start_relief_task

        p = self.build_params()
        name = self.next_layer_name()
        self.chk_live.setChecked(False)   # le calcul complet remplace la couche d'aperçu
        self.bar.setValue(0)
        self.log.clear()
        self._log("Algorithme TopoShape : Révéler le relief")
        self._log("Entrée : %s" % d["path"])
        self._log("Niveau de détail : %d %% — part de la couleur : %d %%" % (
            round(self.sl_detail.value()), round(self.sl_color.value())))
        skip = ("band", "tile_size") if p.mode == "couleur" else (
            "band", "tile_size", "mode", "color_mix", "palette", "relief_gain", "tint", "hypso", "zmin", "zmax",
            "palette_stops")
        skip = skip + ("palette", "zmin", "zmax", "palette_stops")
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

    def export_legend(self):
        """Exporte la legende d'altitude (barre de couleurs + graduation) en image."""
        from .legend import render_legend_image

        d = self.current()
        default = "%s_legende.png" % (d["name"] if d else "relief")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter la légende", default, "PNG (*.png);;JPEG (*.jpg *.jpeg)")
        if not path:
            return
        if not path.lower().endswith((".png", ".jpg", ".jpeg")):
            path += ".png"
        img = render_legend_image(self.palette.stops(), core.ReliefParams().hypso)
        if img.save(path):
            self.iface.messageBar().pushMessage("TopoShape", "Légende exportée : %s" % path, duration=6)
        else:
            self.iface.messageBar().pushMessage("TopoShape", "Échec de l'export de la légende.", level=_msg_level("Warning"))

    def save_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le journal", "journal_topo.txt", "Texte (*.txt)")
        if path:
            with open(path, "w", encoding="utf8") as f:
                f.write(self.log.toPlainText())

    def cancel(self):
        if self._task is not None:
            self._task.cancel()

    def _finished(self, ok, message):
        self._task = None
        if ok:
            self.bar.setValue(100)
        self._log("%s (%.1f s)" % (message, time.time() - self._t0))
        self._update_run_state()
