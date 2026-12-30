#!/usr/bin/python3
"""Unit tests for ClipboardBackup target filtering, fallbacks, and failure reasons."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selection import ClipboardBackup


class FakeAtom:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class FakeDisplay:
    def __init__(self):
        self._atoms = {}

    def intern_atom(self, name):
        return self._atoms.setdefault(name, len(self._atoms) + 1)


class FakeSelectionData:
    def __init__(self, payload=b"", fmt=8, data_type="UTF8_STRING", length=None):
        self._payload = payload
        self._fmt = fmt
        self._type = FakeAtom(data_type) if data_type is not None else None
        self._length = len(payload) if length is None else length

    def get_length(self):
        return self._length

    def get_format(self):
        return self._fmt

    def get_data_type(self):
        return self._type

    def get_data(self):
        return self._payload


class FakeClipboard:
    def __init__(self, targets, responses):
        self._targets = [FakeAtom(t) for t in targets]
        self._responses = responses
        self.requested = []

    def request_targets(self, callback, x):
        callback(self, self._targets, len(self._targets), x)

    def request_contents(self, atom, callback, name):
        self.requested.append(name)
        callback(self, self._responses[name], name)


class ClipboardBackupTests(unittest.TestCase):
    def test_ignores_icccm_protocol_targets(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TIMESTAMP", "TARGETS", "DELETE", "INSERT_SELECTION", "INSERT_PROPERTY", "UTF8_STRING"],
            {"UTF8_STRING": FakeSelectionData(b"hello")},
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertEqual(clip.requested, ["UTF8_STRING"])
        self.assertIn(x.intern_atom("UTF8_STRING"), backup.values)

    def test_skips_refused_legacy_text_when_utf8_present(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "STRING", "COMPOUND_TEXT", "UTF8_STRING", "text/plain;charset=utf-8"],
            {
                "STRING": FakeSelectionData(b"", length=-1),
                "COMPOUND_TEXT": FakeSelectionData(b"", length=-1),
                "UTF8_STRING": FakeSelectionData("سلام".encode("utf-8")),
                "text/plain;charset=utf-8": FakeSelectionData("سلام".encode("utf-8"), data_type="text/plain;charset=utf-8"),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertIn(x.intern_atom("UTF8_STRING"), backup.values)
        self.assertNotIn(x.intern_atom("STRING"), backup.values)

    def test_pure_image_offer_only_fetches_png(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "image/jpeg", "image/png", "image/x-ico"],
            {"image/png": FakeSelectionData(b"fake-png", data_type="image/png")},
        )
        orig_valid = ClipboardBackup._valid_png
        ClipboardBackup._valid_png = staticmethod(lambda data, payload: True)
        try:
            backup = ClipboardBackup(clip, x, owner=123)
        finally:
            ClipboardBackup._valid_png = orig_valid
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertEqual(clip.requested, ["image/png"])

    def test_compound_offer_fails_if_project_target_refused(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "image/png", "application/x-test-project"],
            {
                "image/png": FakeSelectionData(b"png-bytes", data_type="image/png"),
                "application/x-test-project": FakeSelectionData(b"", length=-1),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertTrue(backup.failed)
        self.assertEqual(backup.fail_reason, "size:application/x-test-project=-1")

    def test_compound_offer_fails_on_format_32(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "application/x-test-project"],
            {
                "application/x-test-project": FakeSelectionData(b"\x00" * 8, fmt=32, data_type="application/x-test-project"),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertTrue(backup.failed)
        self.assertTrue(backup.fail_reason.startswith("format:application/x-test-project:bits=32"))

    def test_unsafe_target_reports_reason(self):
        x = FakeDisplay()
        clip = FakeClipboard(["TARGETS", "CUSTOM_OPAQUE_TARGET"], {})
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertTrue(backup.failed)
        self.assertEqual(backup.fail_reason, "unsafe-targets:CUSTOM_OPAQUE_TARGET")


if __name__ == "__main__":
    unittest.main()
