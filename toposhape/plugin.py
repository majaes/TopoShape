# -*- coding: utf-8 -*-
"""Plugin TopoShape : fournisseur Traitement + action menu Raster / barre d'outils."""

import os

from qgis.core import QgsApplication, QgsProcessingProvider, QgsRasterLayer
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

    def initGui(self):
        self.provider = TopoShapeProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

        self.action = QAction(QIcon(ICON), "Révéler le relief (SRTM)…", self.iface.mainWindow())
        self.action.setToolTip("TopoShape : révéler le relief d'un MNT SRTM")
        self.action.triggered.connect(self.run)
        self.iface.addRasterToolBarIcon(self.action)
        self.iface.addPluginToRasterMenu("TopoShape", self.action)

    def unload(self):
        if self.action is not None:
            self.iface.removePluginRasterMenu("TopoShape", self.action)
            self.iface.removeRasterToolBarIcon(self.action)
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None

    def run(self):
        import processing

        params = {}
        layer = self.iface.activeLayer()
        if isinstance(layer, QgsRasterLayer):
            params["INPUT"] = layer.id()
        processing.execAlgorithmDialog(ALG_ID, params)
