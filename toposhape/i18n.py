# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Internationalization: English (default language) and French, with live switching.

UI texts in the code are written in English; `tr()` returns the French translation when the active
language is "fr". The chosen language is remembered in the QGIS settings (TopoShape/language)."""

from qgis.core import QgsSettings

from . import log

SETTINGS_KEY = "TopoShape/language"
LANGUAGES = ("en", "fr")
DEFAULT_LANGUAGE = "en"

_lang = None
_listeners = []


def language():
    global _lang
    if _lang is None:
        value = QgsSettings().value(SETTINGS_KEY, DEFAULT_LANGUAGE)
        _lang = value if value in LANGUAGES else DEFAULT_LANGUAGE
    return _lang


def set_language(code):
    """Changes the language (remembered) and notifies the subscribed windows."""
    global _lang
    if code not in LANGUAGES or code == _lang:
        return
    _lang = code
    QgsSettings().setValue(SETTINGS_KEY, code)
    for fn in list(_listeners):
        try:
            fn()
        except RuntimeError:
            _listeners.remove(fn)   # the widget behind the listener was deleted
        except Exception as e:  # noqa: BLE001  (one failing window must not block the others)
            log.warning("Language change listener failed: %s" % e)


def add_listener(fn):
    if fn not in _listeners:
        _listeners.append(fn)


def remove_listener(fn):
    if fn in _listeners:
        _listeners.remove(fn)


def tr(text):
    """Translates an English source text into the active language (the text itself when untranslated)."""
    if language() == "fr":
        return FR.get(text, text)
    return text


FR = {
    # --- panneau : en-tête, onglets, boutons
    "Settings": "Paramètres",
    "Log": "Journal",
    "About": "À propos",
    "Run": "Exécuter",
    "Close": "Fermer",
    "Cancel": "Annuler",
    "Reset": "Réinitialiser",
    "Reset all settings to their default values": "Remet tous les réglages à leurs valeurs par défaut",
    "Reset to default value": "Réinitialiser à la valeur par défaut",
    # --- couche en entrée
    "Input layer (SRTM DEM)": "Couche en entrée (MNT SRTM)",
    "Select an SRTM layer…": "Sélectionner une couche SRTM…",
    "Select an SRTM raster from disk…": "Sélectionner un raster SRTM sur le disque…",
    "Remove the raster selection": "Retirer la sélection du raster",
    "Select an SRTM DEM": "Sélectionner un MNT SRTM",
    "Rasters (*.tif *.tiff *.hgt *.img *.vrt *.asc);;All files (*)":
        "Rasters (*.tif *.tiff *.hgt *.img *.vrt *.asc);;Tous les fichiers (*)",
    "(disk)": "(disque)",
    "No SRTM raster loaded in QGIS: load one or use “…” to pick one from disk.":
        "Aucun raster SRTM chargé dans QGIS : chargez-en un ou utilisez « … » pour en sélectionner un "
        "sur le disque.",
    "⚠ “%s” is not recognized as an SRTM DEM: %s.": "⚠ « %s » n'est pas reconnu comme un MNT SRTM : %s.",
    # --- raisons de refus (detect.py)
    "file not found": "fichier introuvable",
    "unreadable format": "format non lisible",
    "the raster must have a single band": "le raster doit avoir une seule bande",
    "non-elevation data type": "type de données non altimétrique",
    "palette-based raster (not elevation)": "raster à palette (non altimétrique)",
    "resolution incompatible with SRTM": "résolution incompatible avec SRTM",
    "no valid values": "aucune valeur valide",
    "values outside the elevation range": "valeurs hors plage d'altitudes",
    "constant raster": "raster constant",
    # --- réglages
    "Live preview (visible map area)": "Aperçu en temps réel (zone visible de la carte)",
    "Automatically recomputes the preview layer whenever a setting changes or the map is panned or zoomed. "
    "“Run” computes the full image.":
        "Recalcule automatiquement la couche d'aperçu à chaque changement de réglage et à chaque déplacement ou "
        "zoom de la carte. « Exécuter » calcule l'image complète.",
    "Relief detail level": "Niveau de détail du relief",
    "Rendering mode (gray relief → color)": "Mode de rendu (relief gris → couleur)",
    "0 %: grayscale relief — 100 %: full color (elevation + relief)":
        "0 % : relief en niveaux de gris — 100 % : couleur pleine (altitude + relief)",
    "Elevation palette": "Palette d'altitude",
    "Export legend (image)…": "Exporter la légende (image)…",
    "Saves the elevation color bar as a PNG or JPEG image":
        "Enregistre la barre de couleurs d'altitude en image PNG ou JPEG",
    "Relief definition": "Définition du relief",
    "Z factor (vertical exaggeration)": "Facteur Z (exagération verticale)",
    "Light azimuth (°)": "Orientation de l'éclairage (°)",
    "Light altitude (°)": "Altitude de l'éclairage (°)",
    "Light spread (°, 0 = classic hillshade)": "Dispersion de l'éclairage (°, 0 = ombrage classique)",
    "Image adjustments": "Réglages de l'image",
    "Brightness": "Luminosité",
    "Saturation": "Saturation",
    "Contrast": "Contraste",
    "Gamma": "Gamma",
    "Invert colors": "Inverser les couleurs",
    "Revealed relief": "Relief révélé",
    "[Save to a temporary file]": "[Enregistrer dans un fichier temporaire]",
    "Save the relief": "Enregistrer le relief",
    "Open the output file after running": "Ouvrir le fichier en sortie après l'exécution",
    # --- palette
    "Value": "Valeur",
    "Color": "Couleur",
    "Add a step": "Ajouter un palier",
    "Remove the selected step": "Supprimer le palier sélectionné",
    "Invert the palette colors": "Inverser les couleurs de la palette",
    "Load a palette (.txt)": "Charger une palette (.txt)",
    "Save the palette (.txt)": "Enregistrer la palette (.txt)",
    "Save the palette": "Enregistrer la palette",
    "Load a palette": "Charger une palette",
    "Palette (*.txt)": "Palette (*.txt)",
    "Invalid palette file.": "Fichier de palette invalide.",
    # --- journal
    "Save the log to a file": "Enregistrer le journal dans un fichier",
    "Copy the log to the clipboard": "Copier le journal dans le presse-papiers",
    "Clear the log": "Effacer le journal",
    "Save the log": "Enregistrer le journal",
    "Text (*.txt)": "Texte (*.txt)",
    "TopoShape algorithm: reveal relief": "Algorithme TopoShape : révéler le relief",
    "Input: %s": "Entrée : %s",
    "Detail level: %d %% — color share: %d %%": "Niveau de détail : %d %% — part de la couleur : %d %%",
    "Parameters: %s": "Paramètres : %s",
    "Output: %s": "Sortie : %s",
    "[temporary file]": "[fichier temporaire]",
    "Running…": "Exécution en cours…",
    # --- légende
    "Export the legend": "Exporter la légende",
    "legend": "legende",
    "Legend exported: %s": "Légende exportée : %s",
    "Legend export failed.": "Échec de l'export de la légende.",
    "Elevation (m)": "Altitude (m)",
    "The file “%s” already exists. Overwrite it?": "Le fichier « %s » existe déjà. Le remplacer ?",
    "rotated raster (not supported)": "raster pivoté (non pris en charge)",
    # --- messages (barre de messages QGIS)
    "Done: %s": "Terminé : %s",
    "Layer “%s” added%s.": "Couche « %s » ajoutée%s.",
    " (temporary)": " (temporaire)",
    "Output layer unreadable: %s": "Couche produite illisible : %s",
    "Failed: %s": "Échec : %s",
    "Cancelled.": "Traitement annulé.",
    "(preview)": "(aperçu)",
    # --- plugin
    "TopoShape - Reveal relief": "TopoShape - Révéler le relief",
    "TopoShape: %s": "TopoShape : %s",
    # --- mises à jour (anbmng.com) et soutien
    "Updates from anbmng.com (optional)":
        "Mises à jour depuis anbmng.com (facultatif)",
    "Adds the anbmng.com plugin repository to QGIS (Plugins > Manage and Install Plugins > Settings): "
    "QGIS then tells you when a new version is available. TopoShape sends nothing itself. "
    "Unticking removes the repository.":
        "Ajoute le dépôt de plugins anbmng.com à QGIS (Extensions > Installer/Gérer les extensions > "
        "Paramètres) : "
        "QGIS vous signale alors toute nouvelle version. TopoShape n'envoie rien lui-même. "
        "Décocher retire le dépôt.",
    "The anbmng.com repository was added: QGIS will report new versions (reopen the plugin manager to see it)":
        "Le dépôt anbmng.com a été ajouté : QGIS signalera les nouvelles versions (rouvrez le gestionnaire "
        "d'extensions pour le voir)",
    "The anbmng.com repository was removed": "Le dépôt anbmng.com a été retiré",
    "Support TopoShape": "Soutenir TopoShape",
    "Coming soon: support the development of TopoShape": "Bientôt : soutenir le développement de TopoShape",
    # --- À propos (étiquettes)
    "Developer": "Développeur",
    "Links": "Liens",
    "Repository": "Dépôt",
    "Issue tracker": "Suivi des anomalies",
    "Documentation": "Documentation",
    "Changelog": "Journal des modifications",
    "License": "Licence",
    "Compatibility": "Compatibilité",
    "Credits": "Crédits",
    # --- onglet Télécharger
    "Download": "Télécharger",
    "Tiles": "Tuiles",
    "Show the tile grid, then click a tile to select it or drag a rectangle to select every tile "
    "inside (Ctrl+drag unselects). Pan with the middle button.":
        "Affichez la grille des tuiles, puis cliquez sur une tuile pour la sélectionner ou tracez un rectangle "
        "pour sélectionner toutes les tuiles qu'il contient (Ctrl+glisser pour désélectionner). Déplacez la carte "
        "avec le bouton du milieu.",
    "Pick tiles on the map": "Choisir les tuiles sur la carte",
    "Click to show the tile grid and pick tiles; click again to hide it":
        "Cliquez pour afficher la grille et choisir des tuiles ; cliquez à nouveau pour la masquer",
    "Add a basemap": "Ajouter un fond de carte",
    "Click to add an OpenStreetMap layer under your layers; click again to remove it":
        "Cliquez pour ajouter une couche OpenStreetMap sous vos couches ; cliquez à nouveau pour la retirer",
    "“lat, lon” or tile (N45E006)": "« lat, lon » ou tuile (N45E006)",
    "Go": "Aller",
    "Centre the map on these coordinates or this tile (same as Enter)":
        "Centre la carte sur ces coordonnées ou cette tuile (comme Entrée)",
    "Remove": "Retirer",
    "Clear": "Vider",
    "Source: AWS Terrain Tiles (SRTM 1″, about 30 m, 60°N-56°S). No account needed.":
        "Source : AWS Terrain Tiles (SRTM 1″, environ 30 m, 60°N-56°S). Aucun compte nécessaire.",
    "Download folder": "Dossier de téléchargement",
    "Choose the download folder": "Choisir le dossier de téléchargement",
    "Skip tiles already in the folder": "Ignorer les tuiles déjà présentes dans le dossier",
    "Add the tiles to the project when done": "Ajouter les tuiles au projet à la fin",
    "Combine several tiles into one virtual mosaic (.vrt)":
        "Réunir plusieurs tuiles en une mosaïque virtuelle (.vrt)",
    "Tile index and idea: <a href=\"https://dwtkns.com/srtm30m/\">dwtkns.com/srtm30m</a> (Derek "
    "Watkins). Elevation data: NASA / NGA / USGS, via AWS Open Data.":
        "Index des tuiles et idée : <a href=\"https://dwtkns.com/srtm30m/\">dwtkns.com/srtm30m</a> (Derek "
        "Watkins). Données d'altitude : NASA / NGA / USGS, via AWS Open Data.",
    "Selected tiles: %d": "Tuiles sélectionnées : %d",
    "About %d MB to download (%d tile(s)).": "Environ %d Mo à télécharger (%d tuile(s)).",
    "Select at least one tile on the map.": "Sélectionnez au moins une tuile sur la carte.",
    "No SRTM tile here (sea or outside 60°N-56°S).": "Aucune tuile SRTM ici (mer ou hors de 60°N-56°S).",
    "Type “lat, lon” in degrees (for example 45.5, 6.2) or a tile name.":
        "Saisissez « lat, lon » en degrés (par exemple 45,5, 6,2) ou un nom de tuile.",
    "The basemap could not be added.": "Le fond de carte n'a pas pu être ajouté.",
    "Choose a download folder first.": "Choisissez d'abord un dossier de téléchargement.",
    "Cannot use this folder: %s": "Dossier inutilisable : %s",
    "Downloading %d tile(s) into %s": "Téléchargement de %d tuile(s) dans %s",
    "Download cancelled.": "Téléchargement annulé.",
    "Download failed (see the Log tab).": "Échec du téléchargement (voir l'onglet Journal).",
    "%d tile(s) downloaded.": "%d tuile(s) téléchargée(s).",
    "%d failed (see the Log tab).": "%d en échec (voir l'onglet Journal).",
    "Mosaic: %s": "Mosaïque : %s",
    "TopoShape: download elevation tiles": "TopoShape : téléchargement de tuiles d'altitude",
    "Elevation source": "Source d'altitude",
    "SRTM 1″ · land · 30 m": "SRTM 1″ · terres · 30 m",
    "GEBCO 2026 · land + sea floor · 450 m": "GEBCO 2026 · terres + fonds marins · 450 m",
    "Source: GEBCO_2026 Grid (15 arc-seconds, about 450 m), the reference bathymetry of the world's oceans. "
    "Elevations in metres, negative under water. No account needed.":
        "Source : GEBCO_2026 Grid (15 secondes d'arc, environ 450 m), la bathymétrie de référence des océans du "
        "monde. Altitudes en mètres, négatives sous l'eau. Aucun compte nécessaire.",
    "GEBCO Compilation Group (2026) GEBCO 2026 Grid, doi:10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa, "
    "served by CEDA. Not for navigation or safety at sea.":
        "GEBCO Compilation Group (2026) GEBCO 2026 Grid, doi:10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa, "
        "diffusée par le CEDA. Ne pas utiliser pour la navigation ni la sécurité en mer.",
    "Zoom in to see the GEBCO tile grid": "Zoomez pour voir la grille des tuiles GEBCO",
}
