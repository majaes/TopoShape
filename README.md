# TopoShape

**Reveal the relief of SRTM elevation models in QGIS** — multidirectional hillshade, locally normalized relief,
configurable elevation tints and a live preview.

![QGIS 3.44+ / 4.x](https://img.shields.io/badge/QGIS-3.44%2B%20%7C%204.x-589632?logo=qgis&logoColor=white)
![License: GPL v3+](https://img.shields.io/badge/license-GPL%20v3%2B-blue)
![Version](https://img.shields.io/badge/version-0.9.12-orange)
![Languages: EN / FR](https://img.shields.io/badge/UI-English%20%7C%20Fran%C3%A7ais-lightgrey)

*[Version française](README.fr.md)*

TopoShape turns an SRTM digital elevation model (DEM) into a highly readable relief image. It is built for the
common situation where a plain QGIS hillshade looks flat on 30–90 m SRTM data: the plugin combines a
multidirectional hillshade with a locally normalized relief that brings out valleys, ridges, meanders and
escarpments, even on flat terrain, and can blend in elevation colors.

## Screenshots

![TopoShape in QGIS](docs/images/window_relief_en.png)

**Gray relief** (live preview on the visible map area) and **color relief** (elevation palette + relief):

| Gray relief | Color relief |
|---|---|
| ![Gray relief](docs/images/map_gray.png) | ![Color relief](docs/images/map_color.png) |

**The docked panel** (English / French toggle at the top) and the **About** tab:

| Settings | About |
|---|---|
| ![Panel](docs/images/panel_en.png) | ![About tab](docs/images/about_en.png) |

**Download tab**: pick 1° tiles on the map (SRTM land, GEBCO sea floor), no account needed:

![Download tab](docs/images/download_en.png)

**Bathymetry** (GEBCO, Gulf of Guinea) with a custom sea-floor palette:

![Bathymetry](docs/images/map_bathymetry.png)

The **elevation legend** can be used in print layouts or exported as an image:

![Legend](docs/images/legend_example.png)

## Features

- **Docked panel** on the right of the QGIS window, opened from the toolbar button or from *Plugins ▸ TopoShape* /
  *Raster ▸ TopoShape*.
- **SRTM detection**: the layer list only offers elevation rasters (single band, plausible elevations, 10–200 m pixels),
  from the project or from disk. Nothing is preselected; all settings stay disabled until a layer is chosen.
- **Live preview**: a temporary preview layer is recomputed in the background on the visible map area every time a
  setting changes or the map is panned/zoomed. *Run* computes the full image.
- **Relief detail level** (0–100 %) and **rendering mode** (0 % gray relief → 100 % full color).
- **Configurable elevation palette**: color-ramp button + editable value/color table (add, remove, invert), with
  import/export as QGIS-style text files (`.txt`). Default values adapt to the elevation range of the chosen DEM.
- **Relief definition**: Z factor and light azimuth / altitude / spread.
- **Image adjustments**: brightness, saturation, contrast, gamma, invert colors.
- **Every slider has a numeric field** (type a value or use the arrows for very precise settings) and a reset button;
  a global *Reset* button restores all defaults.
- **Elevation legend** (continuous color bar) attached to color layers — it shows in the Layers panel and in print
  layouts — plus **export of the legend as an image** (PNG/JPEG).
- **Temporary output by default**: layers are real QGIS temporary layers, named `<source>_shape01`, `_shape02`, …
  Give a path under *Revealed relief* to keep the result.
- **Large rasters**: tile-by-tile processing in a background task (cancellable); DEMs in degrees (WGS84) are handled
  automatically.
- **Download tab**: show a 1° tile grid on the QGIS map (like [dwtkns.com/srtm30m](https://dwtkns.com/srtm30m/)),
  click or drag to select tiles and download them into a folder you choose, with no account: SRTM 1″ (land, about 30 m)
  from the public AWS Terrain Tiles, or the GEBCO_2026 grid (land and sea floor, about 450 m) for bathymetry.
  Optional OpenStreetMap basemap, virtual mosaic and automatic loading into the project.
- **Bilingual interface** (English by default, French) with a toggle in the panel; the choice is remembered.
- **Automatic cleanup** of the temporary folder (on QGIS exit, on plugin deactivation/removal, and at startup for
  leftovers of older sessions).
- **Optional update channel** (About tab, off by default): adds the anbmng.com plugin repository to QGIS so it reports new versions.
- Scriptable: hidden Processing algorithm `toposhape:revealrelief`.

## Requirements

| Component | Version |
|---|---|
| QGIS | 3.44 or later (Qt5), 4.x (Qt6) |
| GDAL, NumPy, Python | bundled with QGIS (no extra installation, no SciPy) |
| Tested on | QGIS 3.44.15 and 4.0.1, Windows 11 |

## Installation

- **From the QGIS Plugin Repository** (once published): *Plugins ▸ Manage and Install Plugins…*, search for
  **TopoShape** (tick *Show also experimental plugins* in *Settings* while the plugin is flagged experimental).
- **From a ZIP file**: download `toposhape-<version>.zip` (see [Releases](https://github.com/majaes/TopoShape/releases)
  or build it with `python dev/build_zip.py`), then *Plugins ▸ Manage and Install Plugins… ▸ Install from ZIP*.
- **From the sources (Windows)**: `powershell -ExecutionPolicy Bypass -File install.ps1` copies `toposhape/` into the
  QGIS 3 and QGIS 4 user profiles.

Restart QGIS after installing or updating, then enable **TopoShape** in the plugin manager.

## Usage

1. Open the panel (toolbar button, *Plugins ▸ TopoShape* or *Raster ▸ TopoShape*).
2. Choose an SRTM layer — loaded in QGIS, or picked from disk with “…”.
3. Adjust **Relief detail level** and **Rendering mode**; the preview layer follows every change. In color mode, edit
   the **Elevation palette** (colors, steps, or load a palette file).
4. Optionally fine-tune the **Relief definition** and **Image adjustments** groups (collapsed by default).
5. Click **Run** to compute the full image. Without an output path a temporary layer is added to the project.
6. For a map layout: add a legend item and pick the generated layer, or click **Export legend (image)…**.

### Elevation palette files

Palettes are plain text files in the QGIS color-map export format (`value,R,G,B,alpha,label`; the first line is a
comment):

```
# Fichier d'export QGIS de palette de couleur
INTERPOLATION:INTERPOLATED
311,47,90,40,255,311
494,127,166,80,255,494
677,201,204,138,255,677
```

### Scripting

```python
import processing

processing.run("toposhape:revealrelief", {
    "INPUT": "/path/to/srtm.tif",
    "OUTPUT": "/path/to/relief.tif",   # or "TEMPORARY_OUTPUT"
})
```

The algorithm is hidden from the Processing toolbox (the panel is the intended interface) but remains available to
scripts and models.

## Temporary files

Temporary layers (the preview and outputs without a path) are GeoTIFF files written to `<TEMP>/toposhape`. They are
deleted when QGIS exits and when the plugin is deactivated or uninstalled (the matching temporary layers are then
removed from the project), and leftovers from earlier sessions are removed at startup. Files used by another running
QGIS instance are never touched. To keep a result, set an output path before running.

## Credits and license

Created and maintained by **ANABA MANGA** ([@majaes](https://github.com/majaes)).
SRTM elevation data: NASA / NGA / USGS. Built with QGIS, GDAL and NumPy.

TopoShape is free software released under the [GNU General Public License v3 or later](LICENSE).

Questions, bug reports and suggestions: please use the [issue tracker](https://github.com/majaes/TopoShape/issues).
See the [changelog](CHANGELOG.md) for the release history and [DEVELOPMENT.md](DEVELOPMENT.md) to contribute.
