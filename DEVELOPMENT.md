# Development

Notes for contributors. TopoShape is a pure-Python QGIS plugin (no compiled code).

## Layout

```
toposhape/            the plugin (what gets installed)
  __init__.py         classFactory
  plugin.py           actions, menus, dock widget, Processing provider, cleanup hooks
  dialog.py           the panel (settings, log, about tabs), live preview wiring
  palette_widget.py   elevation palette editor (color ramp + value/color table, text import/export)
  preview.py          live preview (background QgsTask on the visible map area)
  runner.py           full computation (QgsTask) and output layer creation
  legend.py           elevation legend node + legend image rendering
  tempclean.py        temporary-folder cleanup
  core.py             computation engine (NumPy + GDAL only, no QGIS/Qt dependency)
  detect.py           SRTM raster detection (GDAL only)
  algorithm.py        hidden Processing algorithm
  i18n.py             English/French strings and language handling
  about.py            "About" tab content
  metadata.txt        plugin metadata (QGIS plugin repository)
tests/                unit tests of the engine
dev/build_zip.py      builds dist/toposhape-<version>.zip
install.ps1           copies the plugin into the QGIS 3 / QGIS 4 profiles (Windows)
docs/images/          README screenshots
```

## Design notes

- **Engine** (`core.py`): Horn gradients, multidirectional hillshade, locally normalized relief (difference to a
  box-blur approximation of a Gaussian, divided by the local contrast), then optional elevation colors and image
  adjustments. Large rasters are read in padded tiles. `render_window()` computes a window of the raster for the live
  preview, subsampling it (and scaling the filter radii) when it is larger than `MAX_PX`.
- **Compatibility Qt5 / Qt6**: only `qgis.PyQt` imports; enums use the scoped form with `try/except` fallbacks;
  `QAction` is imported from `QtGui` when available. No SciPy (not shipped with QGIS 3).
- **Custom Python legend nodes** must be handed over to QGIS with `sip.transferto(node, None)`; otherwise QGIS crashes
  when the legend model reads them.
- **Temporary layers**: files are written under `QStandardPaths.TempLocation` (long form, forward slashes) so that
  `QgsMapLayer.isTemporary()` recognizes them. File names carry the process id (`preview_<pid>`,
  `relief_<pid>_<ms>.tif`) so cleanup never touches another running instance.
- **i18n**: UI strings in the code are English; `i18n.FR` maps them to French. Widgets register their texts with
  `ReliefDialog._t(setter, text)` so the language toggle can re-apply them without rebuilding the panel.

## Download tab

`srtm_tiles.py` (names, bundled index `data/srtm_tiles.txt`), `srtm_download.py` (SRTM engine, no Qt, tested against a local HTTP server in `tests/test_download.py`), `gebco_download.py` (GEBCO engine: reads the rows of the CEDA netCDF with GDAL `/vsicurl/` and the HDF5 driver, one latitude band at a time, and writes one GeoTIFF per 1° tile; tested with a fake band) and `download_tab.py` (tab, source selector, canvas grid item, picker tool, `QgsTask`). Only public services are used: no account, no token, nothing to store. GDAL's global configuration is never changed (thread-local options only).

## Tests

The engine and plugin-logic tests need GDAL and NumPy, available in the Python bundled with QGIS:

```powershell
& "C:\Program Files\QGIS 4.0.1\bin\python-qgis.bat" -m unittest discover -s tests -v
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" -m unittest discover -s tests -v
```

The GUI has no automated test suite; before a release, check manually on QGIS LTR (Qt5) and the latest QGIS (Qt6):
open the panel, pick a layer, move every slider (live preview), switch language, run, export the legend, add a
legend to a print layout, deactivate the plugin (temporary files must disappear).

## Building and installing

```
python dev/build_zip.py            # -> dist/toposhape-<version>.zip
powershell -ExecutionPolicy Bypass -File install.ps1   # install into the QGIS 3 / 4 profiles
```

## Publishing on the QGIS plugin repository

1. Bump `version=` in `toposhape/metadata.txt` and update
   `changelog=` and `CHANGELOG.md`.
2. Build the ZIP and upload it on <https://plugins.qgis.org/plugins/add/> (an OSGeo account is required).
3. Keep `experimental=True` until the plugin has been tested by more users.

## Conventions

- Code comments and UI strings: new UI strings must be written in English and added to `i18n.FR`.
- Commit messages: short imperative summary, details in the body.
- License: GPL v3 or later; keep the `SPDX-License-Identifier` header in every source file.

## Project page on anbmng.com

`metadata.txt` stays standard QGIS. The page texts live in `dev/listing.json` (tagline, description with features,
FAQ, data safety, one brief release note per version, in `fr` and `en`). `python dev/build_zip.py` combines them with
`metadata.txt` into `toposhape/anbmng_listing.json` inside the ZIP; anbmng.com reads that file at upload and pre-fills the
description, features, FAQ, data safety and release notes without overwriting what the owner typed. The build stops when
a field is missing (tagline at most 50 characters, a release note for the current version, FR and EN in step).
For every release: add the version's note to `dev/listing.json`, update `metadata.txt` and rebuild.
