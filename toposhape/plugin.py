# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Plugin TopoShape : fournisseur Traitement + action menu Raster / barre d'outils."""

import os

from qgis.core import QgsApplication, QgsProcessingProvider, QgsSettings
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QTimer, Qt
from qgis.PyQt.QtGui import QIcon

try:  # Qt6 : QAction est dans QtGui ; Qt5 : dans QtWidgets
    from qgis.PyQt.QtGui import QAction
except ImportError:  # pragma: no cover
    from qgis.PyQt.QtWidgets import QAction

from . import i18n, tempclean
from .i18n import tr
from .algorithm import ReliefRevealAlgorithm

HERE = os.path.dirname(__file__)
ICON = os.path.join(HERE, "icon.svg")
ALG_ID = "toposhape:revealrelief"


def _right_area():
    try:
        return Qt.DockWidgetArea.RightDockWidgetArea
    except AttributeError:
        return Qt.RightDockWidgetArea


class TopoShapeProvider(QgsProcessingProvider):
    def id(self):
        return "toposhape"

    def name(self):
        return "TopoShape"

    def longName(self):
        return tr("TopoShape - Reveal relief")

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
        self.dock = None

    def initGui(self):
        self.provider = TopoShapeProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)
        # nettoyage du dossier temporaire : restes des sessions precedentes au demarrage,
        # fichiers de cette session a la fermeture de QGIS ou a la desactivation du plugin
        QTimer.singleShot(3000, tempclean.cleanup)
        QgsApplication.instance().aboutToQuit.connect(self._clean_temp)

        self.action = QAction(QIcon(ICON), "TopoShape", self.iface.mainWindow())
        self.action.setToolTip(tr("TopoShape - Reveal relief"))
        i18n.add_listener(self._retranslate)
        self.action.setCheckable(True)
        self.action.toggled.connect(self.toggle)
        self.toolbar = self.iface.addToolBar("TopoShape")
        self.toolbar.setObjectName("TopoShapeToolbar")
        self.toolbar.addAction(self.action)
        # Entrees directes (sans sous-menu) dans Extensions et Raster
        self.iface.pluginMenu().addAction(self.action)
        self.iface.rasterMenu().addAction(self.action)
        # right after an installation or an update, open the panel once (QGIS has just activated the plugin)
        QTimer.singleShot(1200, self._open_after_install)

    def _open_after_install(self):
        """Opens the panel the first time the plugin runs after being installed (marker file in the plugin folder,
        which disappears when the plugin is removed or replaced, so a reinstall opens it again)."""
        if self.action is None:
            return
        marker = os.path.join(HERE, ".opened_after_install")
        settings_key = "TopoShape/openedAfterInstall"
        if os.path.exists(marker):
            return
        try:
            with open(marker, "w", encoding="utf8") as f:
                f.write("1")
        except OSError:   # read-only plugin folder: remember it in the QGIS settings instead
            settings = QgsSettings()
            if settings.value(settings_key, False, type=bool):
                return
            settings.setValue(settings_key, True)
        self.action.setChecked(True)   # shows the docked panel

    def unload(self):
        i18n.remove_listener(self._retranslate)
        if self.action is not None:
            self.iface.pluginMenu().removeAction(self.action)
            self.iface.rasterMenu().removeAction(self.action)
            self.toolbar.removeAction(self.action)
            self.toolbar.deleteLater()
            self.toolbar = None
            if self.dialog is not None:
                i18n.remove_listener(self.dialog.retranslate)
                self.dialog.preview.remove()
            if self.dock is not None:
                self.iface.removeDockWidget(self.dock)
                self.dock.deleteLater()
            self.dock = None
            self.dialog = None
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        try:
            QgsApplication.instance().aboutToQuit.disconnect(self._clean_temp)
        except (TypeError, RuntimeError):
            pass
        self._clean_temp()

    def _retranslate(self):
        """Changement de langue : infobulle de l'action et titre du panneau."""
        if self.action is not None:
            self.action.setToolTip(tr("TopoShape - Reveal relief"))
        if self.dock is not None:
            self.dock.setWindowTitle(tr("TopoShape - Reveal relief"))

    def _clean_temp(self):
        """Retire du projet les couches temporaires du plugin puis supprime le dossier temporaire."""
        try:
            tempclean.release_project_layers()
            tempclean.cleanup()
        except Exception:  # noqa: BLE001  (ne jamais empecher la fermeture de QGIS)
            pass

    def _ensure_dock(self):
        if self.dock is None:
            from .dialog import ReliefDialog

            self.dialog = ReliefDialog(self.iface)
            self.dock = QgsDockWidget(tr("TopoShape - Reveal relief"), self.iface.mainWindow())
            self.dock.setObjectName("TopoShapeDock")
            self.dock.setWindowIcon(QIcon(ICON))
            self.dock.setWidget(self.dialog)
            self.dialog.dock = self.dock
            self.iface.addDockWidget(_right_area(), self.dock)
            self.dock.visibilityChanged.connect(self._sync_action)
        return self.dock

    def _sync_action(self, visible):
        if self.action is not None:
            self.action.blockSignals(True)
            self.action.setChecked(bool(visible))
            self.action.blockSignals(False)

    def toggle(self, checked):
        dock = self._ensure_dock()
        if checked:
            self.dialog.refresh_layers()
            dock.show()
            dock.raise_()
        else:
            dock.hide()

    def run(self):
        """Affiche le panneau lateral (utilise aussi par les tests)."""
        self.action.setChecked(True)
        self.toggle(True)
