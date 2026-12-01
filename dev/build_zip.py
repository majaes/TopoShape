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


# Fields anbmng.com reads at upload to fill the project page (description, features, FAQ, data safety, version log)
REQUIRED = ("name", "version", "author", "email", "description", "about", "qgisminimumversion", "qgismaximumversion",
            "tags", "homepage", "tracker", "repository", "changelog", "features", "faq", "data_safety",
            "description_fr", "about_fr", "features_fr", "faq_fr", "data_safety_fr")


def read_metadata():
    """[general] section as the website reads it: lowercase keys, indented lines continue the previous value."""
    values, key, in_general = {}, None, False
    with open(os.path.join(PLUGIN, "metadata.txt"), encoding="utf-8-sig") as f:
        for raw in f.read().splitlines():
            if raw.strip().startswith("["):
                in_general = raw.strip().lower() == "[general]"
                continue
            if not in_general or not raw.strip() or raw.strip()[0] in "#;":
                continue
            if raw[0] in (" ", chr(9)) and key:
                values[key] += chr(10) + raw.strip()
            elif "=" in raw:
                key, value = raw.split("=", 1)
                key = key.strip().lower()
                values[key] = value.strip()
    return values


def check_metadata():
    """Stops the build when a field the website needs is missing or the faq is malformed."""
    meta = read_metadata()
    missing = [k for k in REQUIRED if not meta.get(k)]
    problems = ["missing or empty: " + ", ".join(missing)] if missing else []
    for key in ("faq", "faq_fr"):
        lines = [ln for ln in meta.get(key, "").splitlines() if ln]
        if lines and (len(lines) % 2 or any(not ln.startswith(("Q:", "A:")) for ln in lines)
                      or any(ln.startswith("Q:") == lines[i + 1].startswith("Q:") for i, ln in enumerate(lines[:-1]))):
            problems.append("%s must alternate 'Q: ...' and 'A: ...' lines" % key)
    if problems:
        raise SystemExit("metadata.txt: " + "; ".join(problems))
    return meta


def main():
    check_metadata()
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
