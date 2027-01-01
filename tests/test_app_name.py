"""Checks that the app calls itself "Ward's Calculator" everywhere people see it.

Run from the project folder with:
    python3 -m unittest discover -s tests -v
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

# Use a temporary home folder so the tests never touch your real settings.
TEMP_HOME = tempfile.TemporaryDirectory()
os.environ["HOME"] = TEMP_HOME.name

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import calc
from gi.repository import Gdk

NAME = "Ward's Calculator"


class AppNameTests(unittest.TestCase):
    @unittest.skipIf(Gdk.Display.get_default() is None, "needs a desktop screen")
    def test_window_title(self):
        app = calc.CalculatorApp()
        app.register(None)
        window = calc.CalculatorWindow(app)
        self.assertEqual(window.get_title(), NAME)
        self.assertEqual(window.get_titlebar().get_title(), NAME)
        window.destroy()

    def test_app_menu_entry(self):
        workflow = (PROJECT / ".github/workflows/release-deb.yml").read_text()
        self.assertIn(f"Name={NAME}\n", workflow)

    def test_readme_title(self):
        first_line = (PROJECT / "README.md").read_text().splitlines()[0]
        self.assertEqual(first_line, f"# {NAME}")

    def test_settings_and_updates_keep_working(self):
        # These must stay "ward-calc", or upgrades would lose settings.
        self.assertEqual(calc.REPO_NAME, "ward-calc")
        self.assertEqual(calc.CONFIG_PATH.parent.name, "ward-calc")


if __name__ == "__main__":
    unittest.main()
