"""Check when t3-frontend-sync may replace the build folder T3 loads."""

import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(root, home):
    os.environ["T3_FRONTEND_ROOT"] = str(root)
    module = runpy.run_path(str(ROOT / "scripts/t3-frontend-sync"))
    module["swap"].__globals__["DESKTOP_SETTINGS"] = home / "desktop-settings.json"
    return module


def build(directory, version):
    directory.mkdir(parents=True)
    (directory / "index.html").write_text("<!doctype html>")
    (directory / ".t3-frontend.json").write_text(json.dumps({"version": version}))


class SwapTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "frontend"
        self.home = Path(temporary.name)
        self.root.mkdir()
        self.sync = load(self.root, self.home)
        self.notes = []
        globals_ = self.sync["swap"].__globals__
        globals_["notify"] = lambda title, body: self.notes.append(title)
        globals_["running_app"] = lambda: self.app
        self.app = None

    def use_current(self):
        (self.home / "desktop-settings.json").write_text(
            json.dumps({"customFrontend": {"directory": str((self.root / "current").resolve())}})
        )

    def version(self, name):
        return self.sync["build_version"](self.root / name)

    def test_swaps_while_t3_is_closed_and_keeps_the_previous_build(self):
        build(self.root / "current", "1")
        build(self.root / "staged", "2")
        self.use_current()
        self.assertTrue(self.sync["swap"]({}))
        self.assertEqual(self.version("current"), "2")
        self.assertEqual(self.version("previous"), "1")
        self.assertFalse((self.root / "staged").exists())

    def test_waits_while_t3_is_open_on_the_current_build(self):
        build(self.root / "current", "1")
        build(self.root / "staged", "2")
        self.use_current()
        self.app = (123, "1")
        self.assertFalse(self.sync["swap"]({}))
        self.assertEqual(self.version("current"), "1")
        self.assertEqual(self.version("staged"), "2")
        self.assertEqual(self.notes, [])

    def test_asks_once_for_a_restart_when_t3_updated_itself(self):
        build(self.root / "current", "1")
        build(self.root / "staged", "2")
        self.use_current()
        self.app = (123, "2")
        state = {}
        self.sync["save_state"].__globals__["STATE"] = self.root / "state.json"
        self.assertFalse(self.sync["swap"](state))
        self.assertFalse(self.sync["swap"](state))
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(self.version("current"), "1")

    def test_swaps_while_t3_is_open_on_another_frontend(self):
        build(self.root / "staged", "2")
        self.app = (123, "2")
        self.assertTrue(self.sync["swap"]({}))
        self.assertEqual(self.version("current"), "2")

    def test_nothing_staged_is_a_no_op(self):
        build(self.root / "current", "1")
        self.assertFalse(self.sync["swap"]({}))
        self.assertEqual(self.version("current"), "1")


if __name__ == "__main__":
    unittest.main()
