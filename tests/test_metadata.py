# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""metadata.txt must stay complete: anbmng.com fills the project page (description, features, FAQ, data safety,
version log) from it when the ZIP is uploaded, and the version must agree everywhere."""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dev"))

import build_zip  # noqa: E402


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.meta = build_zip.read_metadata()

    def lines(self, key):
        return [ln for ln in self.meta[key].splitlines() if ln]

    def test_complete_for_the_website(self):
        build_zip.check_metadata()

    def test_version_is_consistent(self):
        version = self.meta["version"]
        for name in ("README.md", "README.fr.md"):
            with open(os.path.join(ROOT, name), encoding="utf8") as f:
                self.assertIn("version-%s-" % version, f.read(), name)
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf8") as f:
            self.assertRegex(f.read(), r"## \[%s\]" % re.escape(version))
        self.assertTrue(self.meta["changelog"].startswith(version))

    def test_changelog_is_brief(self):
        self.assertLessEqual(len(self.meta["changelog"].splitlines()), 12)
        for line in self.meta["changelog"].splitlines():
            self.assertLessEqual(len(line), 140, line)

    def test_faq_pairs(self):
        for key in ("faq", "faq_fr"):
            lines = self.lines(key)
            self.assertEqual([ln[:2] for ln in lines], ["Q:", "A:"] * (len(lines) // 2), key)

    def test_both_languages_have_the_same_number_of_items(self):
        for en, fr in (("features", "features_fr"), ("faq", "faq_fr")):
            self.assertEqual(len(self.lines(en)), len(self.lines(fr)), en)

    def test_links_and_versions(self):
        self.assertTrue(self.meta["homepage"].startswith("https://"))
        self.assertEqual(self.meta["qgisminimumversion"], "3.44")
        self.assertEqual(self.meta["supportsqt6"].lower(), "true")


if __name__ == "__main__":
    unittest.main()
