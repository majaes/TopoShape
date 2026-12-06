# TopoShape

**Révéler le relief des modèles d'élévation SRTM dans QGIS** — ombrage multidirectionnel, relief local normalisé,
teintes d'altitude configurables et aperçu en temps réel.

![QGIS 3.44+ / 4.x](https://img.shields.io/badge/QGIS-3.44%2B%20%7C%204.x-589632?logo=qgis&logoColor=white)
![Licence : GPL v3+](https://img.shields.io/badge/licence-GPL%20v3%2B-blue)
![Version](https://img.shields.io/badge/version-0.9.11-orange)
![Interface : EN / FR](https://img.shields.io/badge/interface-English%20%7C%20Fran%C3%A7ais-lightgrey)

*[English version](README.md)*

TopoShape transforme un modèle numérique d'altitude (MNT) SRTM en une image de relief très lisible. Il répond à une
situation courante : un ombrage QGIS classique paraît plat sur des données SRTM de 30 à 90 m. Le plugin combine un
ombrage multidirectionnel et un relief local normalisé qui fait ressortir talwegs, crêtes, méandres et rebords, même en
zone plate, et peut y mêler des couleurs d'altitude.

## Captures d'écran

![TopoShape dans QGIS](docs/images/window_relief_en.png)

| Relief gris | Relief en couleur |
|---|---|
| ![Relief gris](docs/images/map_gray.png) | ![Relief en couleur](docs/images/map_color.png) |

| Panneau (bascule FR/EN en haut) | Onglet « À propos » |
|---|---|
| ![Panneau](docs/images/panel_fr.png) | ![À propos](docs/images/about_en.png) |

**Onglet Télécharger** : choisissez des tuiles de 1° sur la carte (SRTM terres, GEBCO fonds marins), sans compte :

![Onglet Télécharger](docs/images/download_fr.png)

**Bathymétrie** (GEBCO, golfe de Guinée) avec une palette de fonds marins personnalisée :

![Bathymétrie](docs/images/map_bathymetry.png)

La **légende d'altitude** s'utilise dans une mise en page ou s'exporte en image :

![Légende](docs/images/legend_example.png)

## Fonctionnalités

- **Panneau ancré** à droite de la fenêtre QGIS, ouvert par le bouton de la barre d'outils ou par
  *Extensions ▸ TopoShape* / *Raster ▸ TopoShape*.
- **Détection des SRTM** : la liste ne propose que des rasters d'altitude (une bande, altitudes plausibles, pixels de
  10 à 200 m), du projet ou du disque. Aucune couche n'est présélectionnée ; les réglages restent inactifs tant qu'aucune
  couche n'est choisie.
- **Aperçu en temps réel** : une couche d'aperçu temporaire est recalculée en arrière-plan sur la zone visible à chaque
  changement de réglage, déplacement ou zoom. *Exécuter* calcule l'image complète.
- **Niveau de détail du relief** (0–100 %) et **mode de rendu** (0 % relief gris → 100 % couleur pleine).
- **Palette d'altitude configurable** : bouton de rampe de couleurs + table valeur/couleur modifiable (ajout,
  suppression, inversion), import/export en fichiers texte au format QGIS (`.txt`). Les valeurs proposées s'adaptent à
  la plage d'altitudes du MNT choisi.
- **Définition du relief** : facteur Z, orientation / altitude / dispersion de l'éclairage.
- **Réglages de l'image** : luminosité, saturation, contraste, gamma, inversion des couleurs.
- **Chaque curseur a un champ numérique** (saisie ou flèches pour un réglage très précis) et un bouton de
  réinitialisation ; un bouton *Réinitialiser* global rétablit les valeurs par défaut.
- **Légende d'altitude** (barre de couleurs continue) attachée aux couches couleur — dans le panneau Couches et dans les
  mises en page — et **export de la légende en image** (PNG/JPEG).
- **Sortie temporaire par défaut** : vraies couches temporaires QGIS, nommées `<source>_shape01`, `_shape02`, …
  Renseignez un chemin dans *Relief révélé* pour conserver le résultat.
- **Grands rasters** : traitement par tuiles dans une tâche d'arrière-plan (annulable) ; MNT en degrés (WGS84) gérés
  automatiquement.
- **Onglet Télécharger** : affichez une grille de tuiles de 1° sur la carte QGIS (comme
  [dwtkns.com/srtm30m](https://dwtkns.com/srtm30m/)), cliquez ou tracez pour choisir des tuiles et téléchargez-les dans le
  dossier de votre choix, sans compte : SRTM 1″ (terres, environ 30 m) depuis les AWS Terrain Tiles publiques, ou la grille
  GEBCO_2026 (terres et fonds marins, environ 450 m) pour la bathymétrie. Fond de carte OpenStreetMap, mosaïque virtuelle
  et chargement dans le projet en option.
- **Interface bilingue** (anglais par défaut, français) avec une bascule dans le panneau ; le choix est mémorisé.
- **Nettoyage automatique** du dossier temporaire (fermeture de QGIS, désactivation/suppression du plugin, et au
  démarrage pour les restes d'anciennes sessions).
- **Canal de mise à jour optionnel** (onglet À propos, désactivé par défaut) : ajoute le dépôt de plugins anbmng.com à QGIS pour qu'il signale les nouvelles versions.
- Utilisable par script : algorithme Traitement masqué `toposhape:revealrelief`.

## Prérequis

| Composant | Version |
|---|---|
| QGIS | 3.44 ou plus récent (Qt5), 4.x (Qt6) |
| GDAL, NumPy, Python | fournis avec QGIS (aucune installation, pas de SciPy) |
| Testé sur | QGIS 3.44.15 et 4.0.1, Windows 11 |

## Installation

- **Depuis le dépôt d'extensions QGIS** (une fois publiée) : *Extensions ▸ Installer/Gérer les extensions…*, chercher
  **TopoShape** (cocher *Afficher aussi les extensions expérimentales* tant que l'extension est marquée ainsi).
- **Depuis un ZIP** : télécharger `toposhape-<version>.zip` ([Releases](https://github.com/majaes/TopoShape/releases) ou
  `python dev/build_zip.py`), puis *Extensions ▸ Installer/Gérer ▸ Installer depuis un ZIP*.
- **Depuis les sources (Windows)** : `powershell -ExecutionPolicy Bypass -File install.ps1` copie `toposhape/` dans les
  profils utilisateur QGIS 3 et QGIS 4.

Redémarrez QGIS après l'installation ou une mise à jour, puis activez **TopoShape** dans le gestionnaire d'extensions.

## Utilisation

1. Ouvrir le panneau (bouton de la barre d'outils, *Extensions ▸ TopoShape* ou *Raster ▸ TopoShape*).
2. Choisir une couche SRTM — chargée dans QGIS ou prise sur le disque avec « … ».
3. Régler le **niveau de détail** et le **mode de rendu** ; la couche d'aperçu suit chaque changement. En couleur,
   éditer la **palette d'altitude** (couleurs, paliers ou chargement d'un fichier de palette).
4. Affiner si besoin les groupes **Définition du relief** et **Réglages de l'image** (repliés par défaut).
5. Cliquer sur **Exécuter** pour calculer l'image complète. Sans chemin de sortie, une couche temporaire est ajoutée.
6. Pour une mise en page : ajouter une légende et choisir la couche générée, ou cliquer sur **Exporter la légende
   (image)…**.

## Fichiers temporaires

Les couches temporaires (aperçu et sorties sans chemin) sont des GeoTIFF écrits dans `<TEMP>/toposhape`. Ils sont
supprimés à la fermeture de QGIS et à la désactivation ou désinstallation du plugin (les couches temporaires
correspondantes sont alors retirées du projet) ; les restes des sessions précédentes sont supprimés au démarrage. Les
fichiers utilisés par une autre instance de QGIS ne sont jamais touchés. Pour conserver un résultat, renseignez un
chemin de sortie avant d'exécuter.

## Crédits et licence

Créé et maintenu par **ANABA MANGA** ([@majaes](https://github.com/majaes)).
Données d'altitude SRTM : NASA / NGA / USGS. Réalisé avec QGIS, GDAL et NumPy.

TopoShape est un logiciel libre distribué sous [licence GNU GPL v3 ou ultérieure](LICENSE).

Questions, anomalies et suggestions : merci d'utiliser le [suivi des anomalies](https://github.com/majaes/TopoShape/issues).
Voir le [journal des modifications](CHANGELOG.md) et [DEVELOPMENT.md](DEVELOPMENT.md) pour contribuer.
