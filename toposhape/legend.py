# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Legende d'altitude (barre de couleurs continue) pour les couches couleur produites par TopoShape.

La legende est attachee a la couche : elle apparait dans le panneau Couches et dans l'objet
« Legende » d'une mise en page. Elle n'est pas enregistree dans le projet QGIS."""

from qgis.core import (
    QgsColorRampLegendNode, QgsColorRampLegendNodeSettings, QgsGradientColorRamp, QgsGradientStop,
    QgsMapLayerLegend,
)
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QColor


def _legend_color(rgb, hypso):
    """Meme attenuation que le rendu (0 = neutre, 1 = palette pleine)."""
    return QColor.fromRgbF(*[min(1.0, max(0.0, 0.78 + hypso * (c - 0.78))) for c in rgb])


class _AltitudeLegend(QgsMapLayerLegend):
    def __init__(self, stops, hypso):
        super().__init__()
        self._stops = sorted(stops, key=lambda s: s[0])
        self._hypso = float(hypso)

    def createLayerTreeModelLegendNodes(self, nodeLayer):  # noqa: N802
        vmin, vmax = self._stops[0][0], self._stops[-1][0]
        span = max(vmax - vmin, 1e-6)
        cols = [(_legend_color(c, self._hypso), (v - vmin) / span) for v, c in self._stops]
        mid = [QgsGradientStop(pos, col) for col, pos in cols[1:-1]]
        ramp = QgsGradientColorRamp(cols[0][0], cols[-1][0], False, mid)
        settings = QgsColorRampLegendNodeSettings()
        settings.setUseContinuousLegend(True)
        settings.setSuffix(" m")
        try:   # QGIS >= 3.18 recent : (couche, rampe, reglages, min, max)
            node = QgsColorRampLegendNode(nodeLayer, ramp, settings, vmin, vmax)
        except TypeError:
            node = QgsColorRampLegendNode(nodeLayer, ramp, "%d m" % round(vmin), "%d m" % round(vmax))
        sip.transferto(node, None)   # la propriete passe a QGIS (sinon Python liberait le noeud : plantage)
        return [node]


def apply_legend(layer, params):
    """Legende d'altitude pour une couche couleur ; legende par defaut sinon."""
    if layer is None or not layer.isValid():
        return
    if params.mode == "couleur" and params.palette_stops and len(params.palette_stops) >= 2:
        layer.setLegend(_AltitudeLegend(params.palette_stops, params.hypso))
    else:
        layer.setLegend(QgsMapLayerLegend.defaultRasterLegend(layer))
    layer.triggerRepaint()
