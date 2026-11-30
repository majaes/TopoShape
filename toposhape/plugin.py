# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Plugin TopoShape : fournisseur Traitement + action menu Raster / barre d'outils."""

import os

from qgis.core import QgsApplication, QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

try:  # Qt6 : QAction est dans QtGui ; Qt5 : dans QtWidgets
    from qgis.PyQt.QtGui import QAction
except ImportError:  # pragma: no cover
    from qgis.PyQt.QtWidgets import QAction

from .algorithm import ReliefRevealAlgorithm

HERE = os.path.dirname(__file__)
ICON = os.path.join(HERE, "icon.svg")
ALG_ID = "toposhape:revealrelief"


class TopoShapeProvider(QgsProcessingProvider):
    def id(self):
        return "toposhape"

    def name(self):
        return "TopoShape"

    def longName(self):
        return "TopoShape - relief SRTM"

    def icon(self):
        return QIcon(ICON)

    def loadAlgorithms(self):
        self.addAlgorithm(ReliefRevealAlgorithm())


class TopoShapePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.action = None
        self.toolbar = None
        self.dialog = None

    def initGui(self):
        self.provider = TopoShapeProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

        self.action = QAction(QIcon(ICON), "TopoShape - Révéler le relief…", self.iface.mainWindow())
        self.action.setToolTip("TopoShape : révéler le relief d'un MNT SRTM")
        self.action.triggered.connect(self.run)
        self.toolbar = self.iface.addToolBar("TopoShape")
        self.toolbar.setObjectName("TopoShapeToolbar")
        self.toolbar.addAction(self.action)
        self.iface.addPluginToRasterMenu("TopoShape", self.action)
        self.iface.addPluginToMenu("TopoShape", self.action)

    def unload(self):
        if self.action is not None:
            self.iface.removePluginRasterMenu("TopoShape", self.action)
            self.iface.removePluginMenu("TopoShape", self.action)
            self.toolbar.removeAction(self.action)
            self.toolbar.deleteLater()
            self.toolbar = None
            if self.dialog is not None:
                self.dialog.preview.remove()
                self.dialog.close()
            self.dialog = None
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None

    def run(self):
        from .dialog import ReliefDialog

        if self.dialog is None:
            self.dialog = ReliefDialog(self.iface)
        self.dialog.refresh_layers()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
