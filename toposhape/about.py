# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Contenu de l'onglet « À propos » (HTML, anglais / français)."""

import configparser
import os

REPO = "https://github.com/majaes/TopoShape"
TRACKER = REPO + "/issues"
DOCS = REPO + "#readme"
CHANGELOG = REPO + "/blob/main/CHANGELOG.md"
LICENSE_URL = "https://www.gnu.org/licenses/gpl-3.0.html"
SUPPORT_URL = "https://boutique.anbmng.com/prd_aqlibv1z"      # donation page (opens in the browser)
DEVELOPER = "ANABA MANGA"
DEVELOPER_PROFILE = "https://github.com/majaes"


def metadata():
    """Lit metadata.txt (version, etc.)."""
    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read(os.path.join(os.path.dirname(__file__), "metadata.txt"), encoding="utf8")
        return dict(cfg["general"])
    except (configparser.Error, KeyError, OSError):
        return {}


def about_html(lang, version=None):
    meta = metadata()
    version = version or meta.get("version", "")
    fr = lang == "fr"
    t = (lambda en, fr_: fr_ if fr else en)
    return """
<h2 style="margin-bottom:0">TopoShape</h2>
<p style="margin-top:2px"><b>{tagline}</b> &nbsp;—&nbsp; {ver} {version}</p>
<p>{desc}</p>

<h3>{h_dev}</h3>
<p><b>{dev}</b><br>
GitHub : <a href="{profile}">@majaes</a><br>
{contact}</p>

<h3>{h_links}</h3>
<ul>
<li>{l_repo} : <a href="{repo}">{repo}</a></li>
<li>{l_tracker} : <a href="{tracker}">{tracker}</a></li>
<li>{l_docs} : <a href="{docs}">README</a></li>
<li>{l_changelog} : <a href="{changelog}">CHANGELOG.md</a></li>
</ul>

<h3>{h_license}</h3>
<p>{license}</p>

<h3>{h_compat}</h3>
<p>{compat}</p>

<h3>{h_sources}</h3>
<ul>
<li>{src_srtm}</li>
<li>{src_gebco}</li>
</ul>

<h3>{h_credits}</h3>
<p>{credits}</p>
""".format(
        tagline=t("Reveal the relief of SRTM elevation models", "Révéler le relief des modèles d'élévation SRTM"),
        ver=t("Version", "Version"), version=version,
        desc=t(
            "TopoShape turns an SRTM DEM into a highly readable relief image: multidirectional hillshade combined "
            "with a locally normalized relief, optional elevation tints (configurable palette), warm/cool light "
            "tones and image adjustments, with a live preview on the visible map area and an elevation legend "
            "for print layouts.",
            "TopoShape transforme un MNT SRTM en une image de relief très lisible : ombrage multidirectionnel "
            "combiné à un relief local normalisé, teintes d'altitude optionnelles (palette configurable), tons "
            "chauds/froids de la lumière et réglages d'image, avec un aperçu en temps réel sur la zone visible de "
            "la carte et une légende d'altitude pour les mises en page."),
        h_dev=t("Developer", "Développeur"), dev=DEVELOPER, profile=DEVELOPER_PROFILE,
        contact=t("Questions, bug reports and suggestions: please use the issue tracker below.",
                  "Questions, anomalies et suggestions : merci d'utiliser le suivi des anomalies ci-dessous."),
        h_links=t("Links", "Liens"),
        l_repo=t("Repository", "Dépôt"), repo=REPO,
        l_tracker=t("Issue tracker", "Suivi des anomalies"), tracker=TRACKER,
        l_docs=t("Documentation", "Documentation"), docs=DOCS,
        l_changelog=t("Changelog", "Journal des modifications"), changelog=CHANGELOG,
        h_license=t("License", "Licence"),
        license=t("Free software released under the <a href=\"%s\">GNU General Public License v3</a> or later."
                  % LICENSE_URL,
                  "Logiciel libre distribué sous <a href=\"%s\">licence GNU GPL v3</a> ou ultérieure." % LICENSE_URL),
        h_compat=t("Compatibility", "Compatibilité"),
        compat=t("QGIS 3.44 and later (Qt5) and QGIS 4.x (Qt6). Uses only GDAL and NumPy, both shipped with QGIS.",
                 "QGIS 3.44 et suivants (Qt5) et QGIS 4.x (Qt6). Utilise uniquement GDAL et NumPy, fournis avec QGIS."),
        h_sources=t("Download tab sources", "Sources de l'onglet Télécharger"),
        src_srtm=t("<b>SRTM 1″</b> (land, about 30 m, 60°N-56°S): AWS Terrain Tiles, no account needed. "
                   "Elevation data: NASA / NGA / USGS, via AWS Open Data. Tile index and idea: "
                   "<a href=\"https://dwtkns.com/srtm30m/\">dwtkns.com/srtm30m</a> (Derek Watkins).",
                   "<b>SRTM 1″</b> (terres, environ 30 m, 60°N-56°S) : AWS Terrain Tiles, aucun compte nécessaire. "
                   "Données d'altitude : NASA / NGA / USGS, via AWS Open Data. Index des tuiles et idée : "
                   "<a href=\"https://dwtkns.com/srtm30m/\">dwtkns.com/srtm30m</a> (Derek Watkins)."),
        src_gebco=t("<b>GEBCO_2026 Grid</b> (15 arc-seconds, about 450 m), the reference bathymetry of the world's "
                    "oceans. Elevations in metres, negative under water. No account needed. GEBCO Compilation Group "
                    "(2026) GEBCO 2026 Grid, doi:10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa, "
                    "served by the Australian Antarctic Data Centre mirror on "
                    "Source Cooperative, or by CEDA. "
                    "Not for navigation or safety at sea.",
                    "<b>GEBCO_2026 Grid</b> (15 secondes d'arc, environ 450 m), la bathymétrie de référence des "
                    "océans du monde. Altitudes en mètres, négatives sous l'eau. Aucun compte nécessaire. GEBCO "
                    "Compilation Group (2026) GEBCO 2026 Grid, doi:10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa, "
                    "diffusée par le miroir de l'Australian Antarctic Data Centre "
                    "(Source Cooperative) ou par le CEDA. Ne pas utiliser pour la navigation ni la sécurité en mer."),
        h_credits=t("Credits", "Crédits"),
        credits=t("Elevation data: NASA / NGA / USGS (SRTM) and GEBCO Compilation Group. "
                  "Built with QGIS, GDAL and NumPy.",
                  "Données d'altitude : NASA / NGA / USGS (SRTM) et GEBCO Compilation Group. "
                  "Réalisé avec QGIS, GDAL et NumPy."),
    )
