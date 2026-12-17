# Changelog

All notable changes to TopoShape are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

## [0.9.14] - 2026-12-17

### Changed
- The "Support TopoShape" button is active: it opens the donation page (https://boutique.anbmng.com/prd_aqlibv1z) in the external browser. The plugin stores and sends nothing.

## [0.9.13] - 2026-12-06

### Changed
- The plugin is no longer flagged experimental in `metadata.txt`.

## [0.9.12] - 2026-12-06

### Fixed
- Sea-floor depths below -500 m (GEBCO) were treated as invalid and drawn blank; the valid range is now -11 500 m to 9 000 m, and the palette editor accepts it.

## [0.9.11] - 2026-12-06

### Fixed
- Security scan of plugins.qgis.org: the only critical finding (a silent `try/except/pass` when restoring the map view) now writes to the log.
- Qt6 compatibility check: every Qt/QGIS enumeration is written in its scoped form (`QgsTask.Flag.CanCancel`, `Qt.DockWidgetArea.RightDockWidgetArea`, ...), the Qt5 fallbacks are removed (QGIS 3.44 already provides them).

### Changed
- `metadata.txt`: the deprecated `supportsQt6` flag is removed (`qgisMaximumVersion=4.99` already declares QGIS 4); the description mentions the GEBCO source.

## [0.9.10] - 2026-12-06

### Fixed
- `metadata.txt` could not be read by plugins.qgis.org (a `%` sign in the changelog); the sign is removed and a test now parses the file the way the repository does.

## [0.9.9] - 2026-12-06

### Fixed
- Unloading or reinstalling the plugin no longer fails with « 'NoneType' object has no attribute 'removeAction' »: every unloading step is independent, a failing step is written to the log instead of leaving the plugin half unloaded, and unloading can run more than once.

## [0.9.8] - 2026-12-06

### Changed
- Download tab: an OpenStreetMap layer already present in the project is recognised, so the tiles can be picked on it right away (the basemap button follows the project, and no duplicate layer is added).

## [0.9.7] - 2026-12-06

### Fixed
- GEBCO download stuck at 0 % on a computer that reaches the Internet through a proxy: GDAL ignored the Windows proxy settings (QGIS and the SRTM download use them) and waited for minutes on every request. GDAL now uses the system proxy, with a shorter connection timeout.

## [0.9.6] - 2026-12-06

### Changed
- GEBCO download: the log shows each step (opening the mirror, falling back to the CEDA server and why), and opening the mirror gives up after 12 s per attempt instead of waiting minutes, so the fallback starts sooner.

## [0.9.5] - 2026-12-06

### Changed
- GEBCO: the grid is now read first from the public cloud-optimized GeoTIFF mirror on Source Cooperative (Australian Antarctic Data Centre, no account), and from the CEDA netCDF only when the mirror is unreachable. A source is flagged unavailable only when both fail (the CEDA server was returning HTTP 500).
- The check of a download source confirms a failed HEAD request with a one-byte ranged GET before declaring the server down.

### Fixed
- Adding or removing the basemap keeps the visible area of the map instead of zooming to the full extent.

## [0.9.4] - 2026-12-06

### Fixed
- Cancel now answers at once during a download, even when the server is slow or stalled (the network work runs in a helper thread that stops by itself); the GEBCO progress is finer and its network timeout shorter.
- The check of a download source takes at most a few seconds (one HEAD request, hard 6 s deadline): a slow answer no longer blocks the download, only a clearly dead server (no connection, 404, 5xx) does, and no check is made while a download runs.
- The panel can be made narrower (minimum width 270 px instead of 360), so it no longer prevents shrinking the QGIS window.

## [0.9.3] - 2026-12-05

### Added
- **Download tab** (after Settings): a button shows the 1° tile grid on the QGIS map canvas (click again to hide it), click or drag to select tiles, download them into a folder chosen by the user with no account: SRTM 1″ (land, about 30 m) from the public AWS Terrain Tiles, or the GEBCO_2026 grid (land and sea floor, about 450 m, 15″) for bathymetry, cut by 1° tile from the official file with HTTP range requests. Optional OpenStreetMap basemap button (click again to remove it), virtual mosaic (.vrt) and automatic loading into the project. The list of SRTM tiles comes from https://dwtkns.com/srtm30m/ and is bundled. The Download button stays disabled until a download folder is set, and a source that does not answer (checked in the background when the tab opens or the source changes) is flagged with a warning so that no useless download is attempted; the sources' details are in the About tab. The tile picker is available once the basemap is added, and while a download runs every option except Cancel is locked. Downloaded GEBCO tiles can be processed from the Settings tab (the DEM detection now accepts 15 arc-second grids and depths down to -11 500 m). The log has one sub-tab for the processing and one for the downloads. Hardening: the archive of an SRTM tile is limited to the size of a tile, a failed GEBCO write leaves no partial file, the check boxes of the Download tab wrap instead of widening the panel (French), and Run opens the Log tab by name.
- The ZIP embeds `toposhape/anbmng_listing.json` (generated from `metadata.txt` and `dev/listing.json`): description, features, FAQ, data safety and a brief release note in French and English, which anbmng.com reads at upload to fill the project page. The build stops when something is missing; the ZIP now also contains the `LICENSE`.

## [0.9.2] - 2026-11-30

### Fixed
- The startup cleanup no longer deletes the preview folder of the panel that opens automatically (the preview failed
  right after an install).
- The layer list refreshes when layers are added to or removed from the project.
- The plugin no longer switches GDAL to exception mode for the whole QGIS process; errors are checked explicitly.
- A cancelled or failed run deletes its partial output file.
- Rotated rasters are rejected with a clear message; SRTM detection results are cached.
- Running over an existing output file asks for confirmation.
- A temporary folder owned by a process we cannot query (access denied) is treated as still in use.

### Added
- Tests for cancellation, GDAL state, rotated rasters, detection cache, temporary-folder rules, translations and
  palette files (27 tests, run on QGIS 3.44 and 4.0).
- Plugin messages go to the QGIS log panel (tab “TopoShape”); `.flake8` configuration (120 columns).

### Removed
- Stray `*_styles.db` files from the repository (now ignored).

### Changed
- Source comments and docstrings are now in English.
- The panel opens automatically once right after the plugin is installed or updated (marker file in the plugin folder;
  a reinstall opens it again, normal QGIS starts do not).
- The “Language” text next to the EN | FR toggle is removed.

## [0.9.1] - 2026-11-30

### Added
- Optional update channel: the **About** tab has a box (off by default) that adds the anbmng.com plugin repository
  (`https://anbmng.com/plugins.xml`, entry name “ANB MNG”) to the QGIS plugin manager, so QGIS reports new versions. The
  plugin sends no request itself; an existing entry is never overwritten, and unticking only removes what the plugin added.
- “Support TopoShape” button at the bottom of the panel, inactive for now (the donation page is not set up yet; it sends
  nothing and contacts no server).

## [0.9.0] - 2026-11-30

First public release.

### Added
- Docked panel (right side of the QGIS window) with a **live preview** computed on the visible map area, refreshed on
  every setting change, pan and zoom.
- Detection of SRTM rasters (the layer list only offers elevation rasters) with selection from the project or from disk.
- **Relief detail level** slider (0-100 %) and **rendering mode** slider blending gray relief into elevation colors.
- Fully configurable **elevation palette**: color ramp button + value/color table, import/export as QGIS-style text
  files (`.txt`).
- **Image adjustments**: brightness, saturation, contrast, gamma, invert colors.
- **Relief definition** group: Z factor, light azimuth / altitude / spread.
- **Elevation legend** attached to color layers (Layers panel and print layouts) and export of the legend as an image.
- Temporary output layers (the default) recognized by QGIS as temporary; the temporary folder is cleaned on QGIS exit,
  on plugin deactivation and at startup.
- **Bilingual interface** (English by default, French) with a language toggle, and an **About** tab.
- Background computation (cancellable), tile-by-tile processing for very large rasters, DEMs in degrees (WGS84)
  handled automatically.
- Hidden Processing algorithm `toposhape:revealrelief` for scripting (`processing.run`).
- Compatible with QGIS 3.44+ (Qt5) and QGIS 4.x (Qt6).

[0.9.2]: https://github.com/majaes/TopoShape/releases/tag/v0.9.2
[0.9.1]: https://github.com/majaes/TopoShape/releases/tag/v0.9.1
[0.9.0]: https://github.com/majaes/TopoShape/releases/tag/v0.9.0
