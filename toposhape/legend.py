# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Elevation legend (continuous color bar) for the color layers produced by TopoShape.

The legend is attached to the layer: it shows in the Layers panel and in a layout's “Legend” item.
It is not saved in the QGIS project."""

from qgis.core import (
    QgsColorRampLegendNode, QgsColorRampLegendNodeSettings, QgsGradientColorRamp, QgsGradientStop,
    QgsMapLayerLegend,
)
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QColor


def _legend_color(rgb, hypso):
    """Same attenuation as the rendering (0 = neutral, 1 = full palette)."""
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
        try:   # recent QGIS: (layer, ramp, settings, min, max)
            node = QgsColorRampLegendNode(nodeLayer, ramp, settings, vmin, vmax)
        except TypeError:
            node = QgsColorRampLegendNode(nodeLayer, ramp, "%d m" % round(vmin), "%d m" % round(vmax))
        sip.transferto(node, None)   # ownership passes to QGIS (otherwise Python frees the node: crash)
        return [node]


def apply_legend(layer, params):
    """Elevation legend for a color layer; default legend otherwise."""
    if layer is None or not layer.isValid():
        return
    if params.mode == "couleur" and params.palette_stops and len(params.palette_stops) >= 2:
        layer.setLegend(_AltitudeLegend(params.palette_stops, params.hypso))
    else:
        layer.setLegend(QgsMapLayerLegend.defaultRasterLegend(layer))
    layer.triggerRepaint()


def render_legend_image(stops, hypso, title="Elevation (m)", width=380, height=720):
    """Vertical color bar with graduation (palette step elevations) -> QImage (white background)."""
    from qgis.PyQt.QtCore import QPointF, QRectF
    from qgis.PyQt.QtGui import QFont, QImage, QLinearGradient, QPainter, QPen

    pts = sorted(stops, key=lambda s: s[0])
    vmin, vmax = pts[0][0], pts[-1][0]
    span = max(vmax - vmin, 1e-6)
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    font = QFont()
    font.setPixelSize(22)
    p.setFont(font)
    p.setPen(QColor("black"))
    p.drawText(QPointF(24, 40), title)

    top, bottom, x0, bw = 70, height - 40, 24, 64
    grad = QLinearGradient(0, top, 0, bottom)          # top = maximum elevation
    for v, c in pts:
        grad.setColorAt(1.0 - (v - vmin) / span, _legend_color(c, hypso))
    p.fillRect(QRectF(x0, top, bw, bottom - top), grad)
    p.setPen(QPen(QColor(90, 90, 90), 1.5))
    p.drawRect(QRectF(x0, top, bw, bottom - top))

    p.setPen(QColor(20, 20, 20))
    last_y = None
    for v, _c in sorted(pts, key=lambda s: -s[0]):     # top to bottom, without overlapping labels
        y = bottom - (v - vmin) / span * (bottom - top)
        p.drawLine(QPointF(x0 + bw, y), QPointF(x0 + bw + 10, y))
        if last_y is None or abs(y - last_y) >= 26:
            p.drawText(QPointF(x0 + bw + 18, y + 8), "%d m" % round(v))
            last_y = y
    p.end()
    return img
