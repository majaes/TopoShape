# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the installable plugin archive: dist/toposhape-<version>.zip (the version comes from metadata.txt).

Usage (any Python 3):  python dev/build_zip.py
The archive contains a single top-level `toposhape/` folder (what QGIS expects), without caches."""

import configparser
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "toposhape")
DIST = os.path.join(ROOT, "dist")


def version():
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(os.path.join(PLUGIN, "metadata.txt"), encoding="utf8")
    return cfg["general"]["version"].strip()


def main():
    os.makedirs(DIST, exist_ok=True)
    target = os.path.join(DIST, "toposhape-%s.zip" % version())
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, dirs, files in os.walk(PLUGIN):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo")) or name == ".opened_after_install":
                    continue
                full = os.path.join(folder, name)
                z.write(full, os.path.join("toposhape", os.path.relpath(full, PLUGIN)).replace(os.sep, "/"))
    print("Built", target)
    return target


if __name__ == "__main__":
    main()
