# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the installable plugin archive: dist/toposhape-<version>.zip (the version comes from metadata.txt).

Usage (any Python 3):  python dev/build_zip.py
The archive contains a single top-level `toposhape/` folder (what QGIS expects), without caches.

Every build also embeds `toposhape/anbmng_listing.json`, generated from metadata.txt and dev/listing.json:
description, features, FAQ, data-safety lines and the brief release note of the current version. anbmng.com reads it
when the zip is uploaded to fill the plugin page. The build stops if that data is missing or inconsistent."""

import configparser
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "toposhape"
PLUGIN = os.path.join(ROOT, NAME)
DIST = os.path.join(ROOT, "dist")
LISTING_SRC = os.path.join(ROOT, "dev", "listing.json")
MAX_TAGLINE = 50          # the anbmng.com tagline field
MAX_RELEASE_NOTE = 120    # release notes stay brief
REQUIRED_METADATA = ("name", "version", "author", "email", "description", "about", "qgisminimumversion",
                     "qgismaximumversion", "tags", "homepage", "tracker", "repository", "changelog")


def metadata():
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(os.path.join(PLUGIN, "metadata.txt"), encoding="utf-8-sig")
    return cfg["general"]


def version():
    return metadata()["version"].strip()


def build_listing():
    """The listing JSON embedded in the zip; raises ValueError when something is missing or too long."""
    meta = metadata()
    with open(LISTING_SRC, encoding="utf8") as f:
        src = json.load(f)
    ver = meta["version"].strip()
    problems = ["metadata.txt: missing %s" % k for k in REQUIRED_METADATA if not meta.get(k, "").strip()]
    for lang in ("en", "fr"):
        if len(src["tagline"][lang]) > MAX_TAGLINE:
            problems.append("tagline.%s is longer than %d characters" % (lang, MAX_TAGLINE))
        note = src["releases"].get(ver, {}).get(lang, "")
        if not note:
            problems.append("dev/listing.json has no release note for %s (%s)" % (ver, lang))
        elif len(note) > MAX_RELEASE_NOTE:
            problems.append("release note %s (%s) is longer than %d characters" % (ver, lang, MAX_RELEASE_NOTE))
        for part in ("description", "faq", "dataSafety"):
            if not src[part].get(lang):
                problems.append("dev/listing.json: %s.%s is empty" % (part, lang))
        if not src["description"][lang].get("features"):
            problems.append("dev/listing.json: description.%s has no features" % lang)
    for part in ("faq", "dataSafety"):
        if len(src[part]["en"]) != len(src[part]["fr"]):
            problems.append("dev/listing.json: %s differs between en and fr" % part)
    if src["tagline"]["en"] not in meta.get("description", ""):
        problems.append("metadata.txt description must contain the tagline %r" % src["tagline"]["en"])
    if not meta.get("changelog", "").lstrip().startswith(ver):
        problems.append("metadata.txt changelog must start with the current version %s" % ver)
    if problems:
        raise ValueError("; ".join(problems))
    return {
        "schema": 1,
        "name": meta["name"].strip(),
        "version": ver,
        "tagline": src["tagline"],
        "description": src["description"],
        "faq": src["faq"],
        "dataSafety": src["dataSafety"],
        "releaseNotes": src["releases"][ver],
    }


def main():
    try:
        listing = build_listing()
    except ValueError as exc:
        sys.exit("Build stopped: %s" % exc)
    os.makedirs(DIST, exist_ok=True)
    target = os.path.join(DIST, "%s-%s.zip" % (NAME, version()))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        # plugins.qgis.org wants the licence inside the package
        z.write(os.path.join(ROOT, "LICENSE"), "%s/LICENSE" % NAME)
        z.writestr("%s/anbmng_listing.json" % NAME, json.dumps(listing, ensure_ascii=False, indent=2))
        for folder, dirs, files in os.walk(PLUGIN):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo")) or name == ".opened_after_install":
                    continue
                full = os.path.join(folder, name)
                z.write(full, os.path.join(NAME, os.path.relpath(full, PLUGIN)).replace(os.sep, "/"))
    print("Built", target)
    return target


if __name__ == "__main__":
    main()
