# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the plugin logic that needs QGIS libraries but no running QGIS: temporary-folder cleanup rules,
translations and palette text files."""

import ast
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication  # noqa: E402

_APP = QgsApplication.instance() or QgsApplication([], True)

from toposhape import i18n, tempclean  # noqa: E402

PLUGIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "toposhape")


class TempCleanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = tempclean.temp_root
        tempclean.temp_root = lambda: self.tmp.name
        self.root = tempclean.folder()
        os.makedirs(self.root)
        self.me = os.getpid()
        # a really running process that is not us
        self.other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])

    def tearDown(self):
        self.other.kill()
        self.other.wait()
        tempclean.temp_root = self._orig
        self.tmp.cleanup()

    def touch(self, name, folder=False):
        path = os.path.join(self.root, name)
        if folder:
            os.makedirs(path)
            open(os.path.join(path, "a.tif"), "wb").write(b"x")
        else:
            open(path, "wb").write(b"x" * 100)
        return path

    def populate(self):
        return {
            "own_file": self.touch("relief_%d_1.tif" % self.me),
            "own_dir": self.touch("preview_%d" % self.me, folder=True),
            "dead_file": self.touch("relief_99999999_1.tif"),
            "dead_dir": self.touch("preview_99999999", folder=True),
            "legacy": self.touch("relief_1796000000000.tif"),
            "alive_file": self.touch("relief_%d_1.tif" % self.other.pid),
            "alive_dir": self.touch("preview_%d" % self.other.pid, folder=True),
            "foreign": self.touch("notes.txt"),
        }

    def test_startup_purge_never_touches_the_running_process(self):
        """Regression: the startup purge deleted the live preview folder of the freshly opened panel."""
        paths = self.populate()
        tempclean.cleanup(include_own=False)
        self.assertTrue(os.path.exists(paths["own_file"]) and os.path.exists(paths["own_dir"]))
        self.assertFalse(os.path.exists(paths["dead_file"]) or os.path.exists(paths["dead_dir"]))
        self.assertFalse(os.path.exists(paths["legacy"]))
        self.assertTrue(os.path.exists(paths["alive_file"]) and os.path.exists(paths["alive_dir"]))
        self.assertTrue(os.path.exists(paths["foreign"]))

    def test_exit_cleanup_removes_this_session_too(self):
        paths = self.populate()
        tempclean.cleanup()
        self.assertFalse(os.path.exists(paths["own_file"]) or os.path.exists(paths["own_dir"]))
        self.assertTrue(os.path.exists(paths["alive_file"]) and os.path.exists(paths["foreign"]))

    def test_own_only_keeps_other_sessions(self):
        paths = self.populate()
        tempclean.cleanup(own_only=True)
        self.assertFalse(os.path.exists(paths["own_file"]))
        self.assertTrue(os.path.exists(paths["dead_file"]) and os.path.exists(paths["legacy"]))

    def test_empty_folder_is_removed(self):
        self.touch("relief_%d_1.tif" % self.me)
        tempclean.cleanup()
        self.assertFalse(os.path.isdir(self.root))

    def test_pid_alive(self):
        self.assertTrue(tempclean.pid_alive(self.me))
        self.assertTrue(tempclean.pid_alive(self.other.pid))
        self.assertFalse(tempclean.pid_alive(99999999))


class I18nTests(unittest.TestCase):
    def source_strings(self):
        found = set()
        for name in os.listdir(PLUGIN_DIR):
            if not name.endswith(".py") or name == "i18n.py":
                continue
            with open(os.path.join(PLUGIN_DIR, name), encoding="utf8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                    if fname in ("tr", "_t", "_label") and node.args:
                        for arg in node.args:
                            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and len(arg.value) > 2:
                                found.add(arg.value)
        return found

    def test_every_ui_string_has_a_french_translation(self):
        missing = sorted(s for s in self.source_strings() if s not in i18n.FR and any(c.isalpha() for c in s))
        self.assertEqual(missing, [], "untranslated UI strings")

    def test_format_placeholders_are_preserved(self):
        for en, fr in i18n.FR.items():
            self.assertEqual(en.count("%s") + en.count("%d"), fr.count("%s") + fr.count("%d"), en)

    def test_default_language_is_english(self):
        self.assertEqual(i18n.DEFAULT_LANGUAGE, "en")
        self.assertEqual(i18n.FR.get("Nonexistent text"), None)


class PaletteFileTests(unittest.TestCase):
    """The palette text file format (QGIS color map export): sample from a real export, then a round trip."""

    SAMPLE = ("# Fichier d'export QGIS de palette de couleur\nINTERPOLATION:INTERPOLATED\n"
              "311,47,90,40,255,311\n493.75,127,166,80,255,494\n676.5,201,204,138,255,677\n"
              "859.25,230,214,168,255,859\n1042,245,238,220,255,1042\n")

    @classmethod
    def setUpClass(cls):
        _APP.initQgis()

    def test_load_and_round_trip(self):
        from toposhape.palette_widget import PaletteEditor

        editor = PaletteEditor()
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "sample.txt")
            open(src, "w", encoding="utf8").write(self.SAMPLE)
            editor.load_file(src)
            stops = editor.stops()
            self.assertEqual(len(stops), 5)
            self.assertEqual([round(v) for v, _ in stops], [311, 494, 677, 859, 1042])
            self.assertEqual([round(c * 255) for c in stops[0][1]], [47, 90, 40])
            out = os.path.join(tmp, "saved.txt")
            editor.save_file(out)
            lines = open(out, encoding="utf8").read().splitlines()
            self.assertEqual(lines[1], "INTERPOLATION:INTERPOLATED")
            editor2 = PaletteEditor()
            editor2.load_file(out)
            self.assertEqual([(round(v), tuple(round(c * 255) for c in rgb)) for v, rgb in editor2.stops()],
                             [(round(v), tuple(round(c * 255) for c in rgb)) for v, rgb in stops])

    def test_invalid_file_is_rejected(self):
        from toposhape.palette_widget import PaletteEditor

        editor = PaletteEditor()
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.txt")
            open(bad, "w", encoding="utf8").write("hello\n")
            with self.assertRaises(ValueError):
                editor.load_file(bad)
            one = os.path.join(tmp, "one.txt")
            open(one, "w", encoding="utf8").write("INTERPOLATION:INTERPOLATED\n10,1,2,3,255,10\n")
            with self.assertRaises(ValueError):
                editor.load_file(one)


if __name__ == "__main__":
    unittest.main()
