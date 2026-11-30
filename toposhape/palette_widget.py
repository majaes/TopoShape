# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Configuration de la palette d'altitude : rampe de couleurs + table Valeur / Couleur / Etiquette."""

from qgis.core import QgsApplication, QgsGradientColorRamp, QgsGradientStop
from qgis.gui import QgsColorButton, QgsColorRampButton, QgsDoubleSpinBox
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QMessageBox, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from . import core

HEADER = "# Fichier d'export QGIS de palette de couleur"


def _icon_button(theme_icons, fallback, tooltip):
    b = QToolButton()
    icon = QIcon()
    for name in theme_icons:
        icon = QgsApplication.getThemeIcon(name)
        if not icon.isNull():
            break
    if icon.isNull():
        b.setText(fallback)
    else:
        b.setIcon(icon)
    b.setToolTip(tooltip)
    return b


def _color_to_rgb(c):
    return (round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4))


def _rgb_to_color(rgb):
    return QColor.fromRgbF(float(rgb[0]), float(rgb[1]), float(rgb[2]))


def default_ramp():
    """Rampe par defaut (Alpin / Imhof)."""
    pts = core.PALETTES["imhof"][1]
    mid = [QgsGradientStop(p, _rgb_to_color(c)) for p, c in pts[1:-1]]
    return QgsGradientColorRamp(_rgb_to_color(pts[0][1]), _rgb_to_color(pts[-1][1]), False, mid)


class PaletteEditor(QWidget):
    """Choix d'une rampe de couleurs (bouton degrade) + table des paliers editable.
    Les altitudes de la table (en metres) sont celles utilisees pour le rendu."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._range = (0.0, 1000.0)
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.ramp_btn = QgsColorRampButton()
        lay.addWidget(self.ramp_btn)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Valeur", "Couleur", "Étiquette"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setMinimumHeight(170)
        lay.addWidget(self.table)

        row = QHBoxLayout()
        self.btn_add = _icon_button(["/symbologyAdd.svg", "/mActionAdd.svg"], "+", "Ajouter un palier")
        self.btn_del = _icon_button(["/symbologyRemove.svg", "/mActionRemove.svg"], "−", "Supprimer le palier sélectionné")
        self.btn_inv = _icon_button(["/mActionReverse.svg", "/mActionReload.svg"], "⇄", "Inverser les couleurs de la palette")
        self.btn_load = _icon_button(["/mActionFileOpen.svg"], "↑", "Charger une palette (.txt)")
        self.btn_save = _icon_button(["/mActionFileSave.svg"], "↓", "Enregistrer la palette (.txt)")
        for b in (self.btn_add, self.btn_del, self.btn_inv, self.btn_load, self.btn_save):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.ramp_btn.colorRampChanged.connect(self._ramp_edited)
        self.table.itemChanged.connect(self._label_edited)
        self.btn_add.clicked.connect(self.add_stop)
        self.btn_del.clicked.connect(self.remove_stop)
        self.btn_inv.clicked.connect(self.invert)
        self.btn_load.clicked.connect(self.load)
        self.btn_save.clicked.connect(self.save)
        self.reset()

    # --------------------------------------------------------------- donnees
    def stops(self):
        """[(altitude_m, (r, v, b) 0-1), ...] tries par altitude."""
        out = []
        for r in range(self.table.rowCount()):
            out.append((float(self.table.cellWidget(r, 0).value()), _color_to_rgb(self.table.cellWidget(r, 1).color())))
        return sorted(out, key=lambda s: s[0])

    def set_range(self, zmin, zmax):
        """Nouvelle plage d'altitudes (nouveau MNT) : la rampe est reetalee dessus."""
        if zmax - zmin < 1:
            zmax = zmin + 1
        self._range = (float(zmin), float(zmax))
        self._ramp_to_rows()

    def reset(self):
        self._set_ramp(default_ramp())
        self._ramp_to_rows()

    # --------------------------------------------------- rampe <-> table
    def _set_ramp(self, ramp):
        self.ramp_btn.blockSignals(True)
        self.ramp_btn.setColorRamp(ramp)
        self.ramp_btn.blockSignals(False)

    def _ramp_points(self):
        """[(position 0-1, QColor)] de la rampe actuelle."""
        ramp = self.ramp_btn.colorRamp()
        if isinstance(ramp, QgsGradientColorRamp):
            pts = [(0.0, ramp.color1())] + [(s.offset, s.color) for s in ramp.stops()] + [(1.0, ramp.color2())]
            return sorted(pts, key=lambda p: p[0])
        return [(i / 6.0, ramp.color(i / 6.0)) for i in range(7)]

    def _ramp_to_rows(self):
        z0, z1 = self._range
        self._fill([(z0 + pos * (z1 - z0), col) for pos, col in self._ramp_points()])

    def _rows_to_ramp(self):
        pts = self.stops()
        if len(pts) < 2:
            return
        v0, v1 = pts[0][0], pts[-1][0]
        span = max(v1 - v0, 1e-6)
        mid = [QgsGradientStop((v - v0) / span, _rgb_to_color(c)) for v, c in pts[1:-1]]
        self._set_ramp(QgsGradientColorRamp(_rgb_to_color(pts[0][1]), _rgb_to_color(pts[-1][1]), False, mid))

    def _fill(self, items):
        """items : [(valeur, QColor[, etiquette])] -> reconstruit la table."""
        self._busy = True
        self.table.setRowCount(0)
        for it in items:
            self._append_row(it[0], it[1], None, it[2] if len(it) > 2 else None)
        self._busy = False
        self.changed.emit()

    def _append_row(self, value, color, index=None, label=None):
        r = self.table.rowCount() if index is None else index
        self.table.insertRow(r)
        sp = QgsDoubleSpinBox()
        sp.setDecimals(0)
        sp.setRange(-1000, 9000)
        sp.setShowClearButton(False)
        sp.setValue(int(value + 0.5) if value >= 0 else round(value))
        btn = QgsColorButton()
        btn.setColor(color)
        btn.setAllowOpacity(False) if hasattr(btn, "setAllowOpacity") else None
        item = QTableWidgetItem(label if label else "%d" % (int(value + 0.5) if value >= 0 else round(value)))
        self.table.setCellWidget(r, 0, sp)
        self.table.setCellWidget(r, 1, btn)
        self.table.setItem(r, 2, item)
        sp.valueChanged.connect(lambda _v, s=sp: self._value_edited(s))
        btn.colorChanged.connect(lambda _c: self._stops_edited())

    # ------------------------------------------------------------- reactions
    def _ramp_edited(self, *_):
        self._ramp_to_rows()

    def _stops_edited(self):
        if self._busy:
            return
        self._rows_to_ramp()
        self.changed.emit()

    def _value_edited(self, spin):
        if self._busy:
            return
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 0) is spin:
                self.table.blockSignals(True)
                self.table.item(r, 2).setText("%d" % round(spin.value()))
                self.table.blockSignals(False)
        self._stops_edited()

    def _label_edited(self, *_):
        pass   # l'etiquette est informative

    # --------------------------------------------------------------- boutons
    def add_stop(self):
        pts = self.stops()
        r = self.table.currentRow()
        if r < 0:
            r = self.table.rowCount() - 1
        r = max(0, min(r, self.table.rowCount() - 1))
        v = self.table.cellWidget(r, 0).value()
        nxt = self.table.cellWidget(r + 1, 0).value() if r + 1 < self.table.rowCount() else v + 100
        col = self.table.cellWidget(r, 1).color()
        self._busy = True
        self._append_row((v + nxt) / 2.0, col, r + 1)
        self._busy = False
        self._stops_edited()

    def remove_stop(self):
        if self.table.rowCount() <= 2:
            return
        r = self.table.currentRow()
        if r < 0:
            r = self.table.rowCount() - 1
        self.table.removeRow(r)
        self._stops_edited()

    def invert(self):
        cols = [self.table.cellWidget(r, 1).color() for r in range(self.table.rowCount())]
        self._busy = True
        for r, col in zip(range(self.table.rowCount()), reversed(cols)):
            self.table.cellWidget(r, 1).setColor(col)
        self._busy = False
        self._stops_edited()

    # ---------------------------------------------- fichiers texte (format QGIS)
    def _rows(self):
        """[(valeur, QColor, etiquette)] trie par valeur."""
        rows = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 2)
            rows.append((float(self.table.cellWidget(r, 0).value()), self.table.cellWidget(r, 1).color(),
                         item.text() if item is not None else ""))
        return sorted(rows, key=lambda x: x[0])

    def save_file(self, path):
        """Ecrit la palette au format texte d'export de palette QGIS (valeur,R,V,B,alpha,etiquette)."""
        lines = [HEADER, "INTERPOLATION:INTERPOLATED"]
        for v, c, label in self._rows():
            lines.append("%s,%d,%d,%d,255,%s" % (("%g" % v), c.red(), c.green(), c.blue(), label or ("%g" % v)))
        with open(path, "w", encoding="utf8") as f:
            f.write("\n".join(lines) + "\n")

    def load_file(self, path):
        """Lit un fichier de palette texte QGIS. Leve ValueError si invalide."""
        items = []
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or line.upper().startswith("INTERPOLATION"):
                    continue
                parts = line.split(",")
                if len(parts) < 4:
                    raise ValueError("ligne invalide : %s" % line)
                value = float(parts[0])
                r, g, b = (int(float(x)) for x in parts[1:4])
                label = ",".join(parts[5:]).strip() if len(parts) > 5 else ""
                items.append((value, QColor(r, g, b), label or ("%g" % value)))
        if len(items) < 2:
            raise ValueError("au moins deux paliers sont necessaires")
        self._fill(items)
        self._rows_to_ramp()

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer la palette", "palette_topo.txt", "Palette (*.txt)")
        if path:
            if not path.lower().endswith(".txt"):
                path += ".txt"
            self.save_file(path)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Charger une palette", "", "Palette (*.txt)")
        if not path:
            return
        try:
            self.load_file(path)
        except (OSError, ValueError):
            QMessageBox.warning(self, "TopoShape", "Fichier de palette invalide.")
