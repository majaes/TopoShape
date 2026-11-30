# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Algorithme Traitement : revelation du relief SRTM (compatible QGIS 3.x / 4.x)."""

from qgis.core import (
    Qgis,
    QgsContrastEnhancement,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterBand,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterString,
    QgsMultiBandColorRenderer,
    QgsRasterLayer,
    QgsSingleBandGrayRenderer,
)

import json
import os

from qgis.PyQt.QtGui import QIcon

from . import core


def _number_type(name):
    try:
        return getattr(Qgis.ProcessingNumberParameterType, name)
    except AttributeError:
        return getattr(QgsProcessingParameterNumber, name)


def _advanced_flag():
    try:
        return Qgis.ProcessingParameterFlag.Advanced
    except AttributeError:
        return QgsProcessingParameterDefinition.FlagAdvanced


def _stretch_algo():
    try:
        return QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum
    except AttributeError:
        return QgsContrastEnhancement.StretchToMinimumMaximum


def _parse_stops(text):
    """JSON [[altitude, [r, v, b]], ...] -> liste de stops, ou None si vide/invalide."""
    if not text or not text.strip():
        return None
    try:
        stops = [(float(a), tuple(float(c) for c in rgb[:3])) for a, rgb in json.loads(text)]
    except (ValueError, TypeError):
        raise QgsProcessingException("Palette personnalisée invalide (JSON attendu).")
    return stops if len(stops) >= 2 else None


def apply_gray_style(layer):
    """Rendu gris fixe 1-255 (0 = pas de donnee)."""
    if not isinstance(layer, QgsRasterLayer) or not layer.isValid():
        return
    if layer.bandCount() >= 3:  # sortie couleur RGBA : rendu RVB + bande alpha
        rgb = QgsMultiBandColorRenderer(layer.dataProvider(), 1, 2, 3)
        if layer.bandCount() >= 4:
            rgb.setAlphaBand(4)
        layer.setRenderer(rgb)
        layer.triggerRepaint()
        return
    renderer = QgsSingleBandGrayRenderer(layer.dataProvider(), 1)
    ce = QgsContrastEnhancement(layer.dataProvider().dataType(1))
    ce.setMinimumValue(1)
    ce.setMaximumValue(255)
    ce.setContrastEnhancementAlgorithm(_stretch_algo())
    renderer.setContrastEnhancement(ce)
    layer.setRenderer(renderer)
    layer.triggerRepaint()


class _GrayStyler(QgsProcessingLayerPostProcessorInterface):
    def postProcessLayer(self, layer, context, feedback):
        apply_gray_style(layer)


_styler_keepalive = None  # le post-processeur doit survivre a processAlgorithm


class ReliefRevealAlgorithm(QgsProcessingAlgorithm):
    INPUT = "INPUT"
    BAND = "BAND"
    AZIMUTH = "AZIMUTH"
    ALTITUDE = "ALTITUDE"
    SPREAD = "SPREAD"
    LOCAL_MIX = "LOCAL_MIX"
    DETAIL_RADIUS = "DETAIL_RADIUS"
    ZFACTOR = "ZFACTOR"
    SMOOTH = "SMOOTH"
    CONTRAST = "CONTRAST"
    MODE = "MODE"
    PALETTE = "PALETTE"
    BRIGHTNESS = "BRIGHTNESS"
    IMG_CONTRAST = "IMG_CONTRAST"
    SATURATION = "SATURATION"
    GAMMA = "GAMMA"
    INVERT = "INVERT"
    PALETTE_STOPS = "PALETTE_STOPS"
    COLOR_MIX = "COLOR_MIX"
    RELIEF_GAIN = "RELIEF_GAIN"
    TINT = "TINT"
    HYPSO = "HYPSO"
    OUTPUT = "OUTPUT"

    def createInstance(self):
        return ReliefRevealAlgorithm()

    def name(self):
        return "revealrelief"

    def displayName(self):
        return "Révéler le relief"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))

    def flags(self):
        # Reste utilisable (menu « Avancé », processing.run, scripts) mais masqué dans la boîte à outils.
        try:
            hide = Qgis.ProcessingAlgorithmFlag.HideFromToolbox
        except AttributeError:
            hide = QgsProcessingAlgorithm.FlagHideFromToolbox
        return super().flags() | hide

    def group(self):
        return "TopoShape"

    def groupId(self):
        return "relief"

    def shortHelpString(self):
        return (
            "Transforme un MNT (SRTM ou autre) en image de relief détaillée.\n\n"
            "Le résultat combine un ombrage multidirectionnel (lumière principale + "
            "dispersion angulaire) et un relief local normalisé qui fait ressortir "
            "talwegs, crêtes, méandres et rebords, même en zone plate.\n\n"
            "• Azimut / altitude : direction et hauteur du soleil.\n"
            "• Dispersion : ouverture angulaire de l'éclairage (0 = ombrage classique).\n"
            "• Part du relief local : 0 = ombrage seul, 1 = relief local seul.\n"
            "• Rayon du détail : taille (pixels) séparant micro-formes et relief régional.\n"
            "• Lissage : atténue le bruit SRTM avant calcul.\n"
            "• Mode couleur : palette d'altitude multipliée par le relief, avec teinte chaude "
            "(versants éclairés) et froide (versants à l'ombre).\n\n"
            "Sortie : GeoTIFF 8 bits (1-255, 0 = pas de donnée) ou RGBA en mode couleur. Les MNT en degrés "
            "(WGS84) sont gérés automatiquement ; traitement par tuiles, adapté aux très grands rasters."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.INPUT, "MNT (SRTM)"))
        self.addParameter(QgsProcessingParameterBand(self.BAND, "Bande", 1, self.INPUT))

        def num(key, label, default, lo, hi, kind="Double", advanced=False):
            p = QgsProcessingParameterNumber(key, label, _number_type(kind), default, False, lo, hi)
            if advanced:
                p.setFlags(p.flags() | _advanced_flag())
            self.addParameter(p)

        num(self.AZIMUTH, "Azimut du soleil (°)", 315.0, 0.0, 360.0)
        num(self.ALTITUDE, "Altitude du soleil (°)", 40.0, 5.0, 85.0)
        num(self.SPREAD, "Dispersion de l'éclairage (°)", 90.0, 0.0, 180.0)
        num(self.LOCAL_MIX, "Part du relief local (0-1)", 0.45, 0.0, 1.0)
        num(self.DETAIL_RADIUS, "Rayon du détail (pixels)", 6.0, 1.0, 50.0)
        num(self.ZFACTOR, "Exagération verticale", 1.0, 0.1, 50.0, advanced=True)
        num(self.SMOOTH, "Lissage préalable (pixels, 0 = aucun)", 0.0, 0.0, 10.0, advanced=True)
        num(self.CONTRAST, "Contraste", 1.15, 0.3, 4.0, advanced=True)
        self.addParameter(QgsProcessingParameterEnum(
            self.MODE, "Mode de rendu", ["Relief (niveaux de gris)", "Couleur (RGB)"], False, 0))
        self.addParameter(QgsProcessingParameterEnum(
            self.PALETTE, "Palette de couleurs (mode couleur)",
            [v[0] for v in core.PALETTES.values()], False, 0))
        num(self.BRIGHTNESS, "Luminosité (-100 à 100)", 0.0, -100.0, 100.0)
        num(self.IMG_CONTRAST, "Contraste de l'image (-100 à 100)", 0.0, -100.0, 100.0)
        num(self.SATURATION, "Saturation (-100 à 100, mode couleur)", 0.0, -100.0, 100.0)
        num(self.GAMMA, "Gamma", 1.0, 0.1, 10.0)
        self.addParameter(QgsProcessingParameterBoolean(self.INVERT, "Inverser les couleurs", False))
        stops = QgsProcessingParameterString(
            self.PALETTE_STOPS, "Palette personnalisée (JSON [[altitude_m, [r, v, b]], ...], 0-1 ; mode couleur)",
            "", False, True)
        stops.setFlags(stops.flags() | _advanced_flag())
        self.addParameter(stops)
        num(self.COLOR_MIX, "Part de la couleur (mode couleur, 0 = gris, 1 = couleur pleine)", 1.0, 0.0, 1.0)
        num(self.RELIEF_GAIN, "Intensité du relief (mode couleur)", 0.8, 0.0, 2.0)
        num(self.TINT, "Teinte chaude / froide (mode couleur)", 0.6, 0.0, 1.0)
        num(self.HYPSO, "Intensité de la couleur d'altitude (mode couleur)", 0.85, 0.0, 1.0)
        self.addParameter(QgsProcessingParameterRasterDestination(self.OUTPUT, "Relief révélé"))

    def processAlgorithm(self, parameters, context, feedback):
        global _styler_keepalive
        layer = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if layer is None:
            raise QgsProcessingException(self.invalidRasterError(parameters, self.INPUT))
        src = layer.source().split("|")[0]
        out = self.parameterAsOutputLayer(parameters, self.OUTPUT, context)

        p = core.ReliefParams(
            band=self.parameterAsInt(parameters, self.BAND, context) or 1,
            azimuth=self.parameterAsDouble(parameters, self.AZIMUTH, context),
            altitude=self.parameterAsDouble(parameters, self.ALTITUDE, context),
            spread=self.parameterAsDouble(parameters, self.SPREAD, context),
            local_mix=self.parameterAsDouble(parameters, self.LOCAL_MIX, context),
            detail_radius=self.parameterAsDouble(parameters, self.DETAIL_RADIUS, context),
            z_factor=self.parameterAsDouble(parameters, self.ZFACTOR, context),
            smooth=self.parameterAsDouble(parameters, self.SMOOTH, context),
            contrast=self.parameterAsDouble(parameters, self.CONTRAST, context),
            mode="couleur" if self.parameterAsEnum(parameters, self.MODE, context) == 1 else "gris",
            palette=list(core.PALETTES)[self.parameterAsEnum(parameters, self.PALETTE, context)],
            brightness=self.parameterAsDouble(parameters, self.BRIGHTNESS, context),
            img_contrast=self.parameterAsDouble(parameters, self.IMG_CONTRAST, context),
            saturation=self.parameterAsDouble(parameters, self.SATURATION, context),
            gamma=self.parameterAsDouble(parameters, self.GAMMA, context),
            invert=self.parameterAsBool(parameters, self.INVERT, context),
            palette_stops=_parse_stops(self.parameterAsString(parameters, self.PALETTE_STOPS, context)),
            color_mix=self.parameterAsDouble(parameters, self.COLOR_MIX, context),
            relief_gain=self.parameterAsDouble(parameters, self.RELIEF_GAIN, context),
            tint=self.parameterAsDouble(parameters, self.TINT, context),
            hypso=self.parameterAsDouble(parameters, self.HYPSO, context),
        )
        feedback.pushInfo("Source : %s" % src)
        try:
            ok = core.run(src, out, p, feedback)
        except Exception as e:  # erreur GDAL / memoire
            raise QgsProcessingException("Échec du calcul du relief : %s" % e)
        if not ok:
            return {}

        if context.willLoadLayerOnCompletion(out):
            _styler_keepalive = _GrayStyler()
            details = context.layerToLoadOnCompletionDetails(out)
            details.setPostProcessor(_styler_keepalive)
        return {self.OUTPUT: out}
