# TopoShape

Plugin QGIS qui révèle le relief des MNT (SRTM ou autre) : ombrage multidirectionnel
combiné à un relief local normalisé, pour faire ressortir talwegs, crêtes, méandres
et rebords, même en zone plate.

- Compatible **QGIS 3.44+ (Qt5)** et **QGIS 4.x (Qt6)** — testé sur 3.44.15 et 4.0.1
- Calcul en numpy + GDAL uniquement (pas de scipy)
- Traitement par tuiles : adapté aux très grands rasters
- Gère les MNT en UTM comme en degrés (WGS84)

## Installation

**Depuis un ZIP** : créer `toposhape.zip` (dossier `toposhape/` à la racine de l'archive),
puis dans QGIS : *Extensions ▸ Installer/Gérer les extensions ▸ Installer depuis un ZIP*.

**Depuis les sources (Windows)** :

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Le script copie `toposhape/` dans les profils `QGIS3` et `QGIS4`. Redémarrer QGIS, puis activer
*TopoShape* dans le gestionnaire d'extensions.

## Utilisation

Ouvrir le panneau latéral (ancré à droite, comme les autres extensions) par le bouton de la barre d'outils **TopoShape**, les menus **Extensions ▸ TopoShape** et **Raster ▸ TopoShape**


1. **Couche en entrée** : la liste ne propose que les rasters SRTM chargés dans QGIS (1 bande, altitudes
   plausibles, pixel de 10 à 200 m). Le bouton « … » permet d'en choisir un sur le disque.
2. **Niveau de détail** : curseur continu de 0 à 100 % (relief doux et lissé → relief détaillé). Chaque curseur a un champ numérique (saisie directe ou flèches haut/bas, pour un réglage très précis) et un bouton de réinitialisation.
   **Mode de rendu** : curseur progressif de 0 % (relief gris) à 100 % (couleur pleine). En couleur, la **palette d'altitude** se configure : rampe de couleurs (bouton dégradé) et table Valeur / Couleur (la rampe couvre les deux colonnes) (ajout, suppression, inversion, chargement et enregistrement au format texte d'export de palette QGIS, `.txt`). Les altitudes proposées s'adaptent à la plage du MNT choisi. Réglages de l'image (gris comme couleur) : luminosité, saturation, contraste, gamma et inversion des couleurs. La sortie couleur est un GeoTIFF RGBA.
3. **Sortie** : fichier GeoTIFF optionnel (case « Ouvrir le fichier en sortie » pour l'ajouter au projet), onglet **Journal**, groupes repliables **Définition du relief** (facteur Z, éclairage) et **Réglages de l'image**. Sans chemin, une couche temporaire est créée et ajoutée
   au projet ; elle porte le nom de la couche d'origine suivi de `_shape01`, `_shape02`, etc.

**Aperçu en temps réel** : la case « Aperçu en temps réel » (cochée par défaut) crée une couche « … (aperçu) » calculée sur la zone visible de la carte. Elle se met à jour à chaque déplacement des curseurs, changement de niveau, de mode ou de palette, et à chaque zoom ou déplacement de la carte. « Exécuter » calcule l'image complète (la couche d'aperçu est alors désactivée, mais reste dans les couches).

**Légende d'altitude** : en mode couleur, la couche générée (et l'aperçu) porte une barre de couleurs continue (altitudes minimale et maximale de la palette). Elle s'affiche dans le panneau Couches et dans l'objet « Légende » d'une mise en page. Elle n'est pas enregistrée dans le projet QGIS. Désélectionner la couche dans le panneau supprime la couche virtuelle d'aperçu. Le bouton « Exporter la légende (image) » enregistre la barre de couleurs (avec les altitudes des paliers) en PNG ou JPEG.

Le calcul tourne en arrière-plan (progression et annulation dans la barre de tâches de QGIS).
Sortie : GeoTIFF 8 bits (valeurs 1–255, 0 = pas de donnée).

L'algorithme n'apparaît pas dans la boîte à outils Traitement ; il reste utilisable par script :
`processing.run("toposhape:revealrelief", {...})`.

## Structure

```
toposhape/
  core.py        moteur de calcul (numpy + GDAL, sans dépendance QGIS)
  algorithm.py   algorithme Traitement
  plugin.py      fournisseur, menu et barre d'outils
  dialog.py      interface (sélecteur SRTM, niveau de détail, sortie)
  detect.py      détection des rasters SRTM
  runner.py      calcul en arrière-plan (QgsTask) et ajout de la couche
  metadata.txt   métadonnées du plugin
install.ps1      installation locale dans les profils QGIS
```

## Licence

Distribué sous licence [GNU GPL v3](LICENSE) ou ultérieure.

## Fichiers temporaires

Les couches temporaires (aperçu, sortie sans chemin) sont des GeoTIFF écrits dans `<TEMP>/toposhape`. Ce dossier est
nettoyé automatiquement : fichiers de la session supprimés à la **fermeture de QGIS** et à la **désactivation ou
suppression du plugin** (les couches temporaires correspondantes sont alors retirées du projet), restes des sessions
précédentes supprimés au **démarrage**. Les fichiers d'une autre instance de QGIS ouverte ne sont pas touchés. Pour
conserver un résultat, renseignez un chemin dans « Relief révélé ».
