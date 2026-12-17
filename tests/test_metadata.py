# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The data anbmng.com reads at upload (metadata.txt + the embedded anbmng_listing.json) must stay complete and
consistent with the version."""

import json
import os
import re
import sys
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dev"))

import build_zip  # noqa: E402


class SupportLinkTests(unittest.TestCase):
    def test_support_url(self):
        from toposhape import about

        self.assertEqual(about.SUPPORT_URL, "https://boutique.anbmng.com/prd_aqlibv1z")


class MetadataTests(unittest.TestCase):
    def test_listing_builds(self):
        listing = build_zip.build_listing()
        self.assertEqual(listing["schema"], 1)
        self.assertEqual(listing["version"], build_zip.version())
        self.assertLessEqual(len(listing["tagline"]["fr"]), 50)

    def test_version_is_consistent(self):
        version = build_zip.version()
        for name in ("README.md", "README.fr.md"):
            with open(os.path.join(ROOT, name), encoding="utf8") as f:
                self.assertIn("version-%s-" % version, f.read(), name)
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf8") as f:
            self.assertRegex(f.read(), r"## \[%s\]" % re.escape(version))

    def test_metadata_is_readable_by_the_plugin_repository(self):
        """plugins.qgis.org parses metadata.txt with a plain ConfigParser (interpolation on): a stray % is refused."""
        import configparser
        import os

        cfg = configparser.ConfigParser()
        path = os.path.join(os.path.dirname(__file__), "..", "toposhape", "metadata.txt")
        self.assertTrue(cfg.read(path, encoding="utf8"))
        self.assertIn("changelog", cfg["general"])

    def test_metadata_changelog_is_brief(self):
        lines = build_zip.metadata()["changelog"].splitlines()
        self.assertLessEqual(len(lines), 12)
        self.assertTrue(all(len(line) <= 140 for line in lines))

    def test_qgis_fields(self):
        meta = build_zip.metadata()
        self.assertTrue(meta["homepage"].startswith("https://"))
        self.assertEqual(meta["qgisminimumversion"], "3.44")
        self.assertNotIn("supportsqt6", meta)                 # deprecated: qgisMaximumVersion declares QGIS 4
        major, minor = (int(x) for x in meta["qgismaximumversion"].split(".")[:2])
        self.assertGreaterEqual((major, minor), (4, 99))

    def test_zip_contains_licence_and_listing(self):
        with zipfile.ZipFile(build_zip.main()) as z:
            names = z.namelist()
            self.assertIn("toposhape/LICENSE", names)
            self.assertIn("toposhape/metadata.txt", names)
            self.assertEqual(json.loads(z.read("toposhape/anbmng_listing.json"))["name"], "TopoShape")


if __name__ == "__main__":
    unittest.main()
