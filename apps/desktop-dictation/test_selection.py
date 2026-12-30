#!/usr/bin/python3
"""Unit tests for ClipboardBackup target filtering, fallbacks, and failure reasons."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selection import ClipboardBackup


def fake_png(width=400, height=300):
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
        + b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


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
    def __init__(self, targets, responses, defer=False):
        self._targets = [FakeAtom(t) for t in targets]
        self._responses = responses
        self._defer = defer
        self.requested = []
        self._pending = []

    def request_targets(self, callback, x):
        if self._defer:
            self._pending.append(lambda: callback(self, self._targets, len(self._targets), x))
        else:
            callback(self, self._targets, len(self._targets), x)

    def request_contents(self, atom, callback, name):
        self.requested.append(name)
        if self._defer:
            self._pending.append(lambda: callback(self, self._responses[name], name))
        else:
            callback(self, self._responses[name], name)

    def pump_one(self):
        self._pending.pop(0)()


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

    def test_flameshot_qt_screenshot_reduces_to_png(self):
        x = FakeDisplay()
        flameshot_targets = [
            "application/x-qt-image", "image/png", "image/bmp", "image/cur",
            "image/ico", "image/jpeg", "image/jpg", "image/pbm", "BITMAP",
            "image/pgm", "image/ppm", "PIXMAP", "image/xbm", "image/xpm",
            "TARGETS", "MULTIPLE", "TIMESTAMP", "SAVE_TARGETS",
        ]
        png_bytes = fake_png(1920, 1080)
        clip = FakeClipboard(
            flameshot_targets,
            {"image/png": FakeSelectionData(png_bytes, data_type="image/png")},
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertEqual(clip.requested, ["image/png"])
        self.assertEqual(set(backup.values), {x.intern_atom("image/png")})

    def test_dual_4k_png_accepted(self):
        x = FakeDisplay()
        png_bytes = fake_png(7680, 2160)
        clip = FakeClipboard(
            ["TARGETS", "image/png", "BITMAP", "PIXMAP"],
            {"image/png": FakeSelectionData(png_bytes, data_type="image/png")},
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)

    def test_preserves_inkscape_svg_and_animated_gif(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "image/png", "image/x-inkscape-svg", "image/svg+xml", "image/gif", "image/jpeg", "BITMAP"],
            {
                "image/png": FakeSelectionData(fake_png(), data_type="image/png"),
                "image/x-inkscape-svg": FakeSelectionData(b"<svg/>", data_type="image/x-inkscape-svg"),
                "image/svg+xml": FakeSelectionData(b"<svg/>", data_type="image/svg+xml"),
                "image/gif": FakeSelectionData(b"GIF89a", data_type="image/gif"),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertEqual(
            set(clip.requested),
            {"image/png", "image/x-inkscape-svg", "image/svg+xml", "image/gif"},
        )
        self.assertEqual(
            set(backup.values),
            {
                x.intern_atom("image/png"),
                x.intern_atom("image/x-inkscape-svg"),
                x.intern_atom("image/svg+xml"),
                x.intern_atom("image/gif"),
            },
        )

    def test_skips_derived_text_targets_and_moz_refusals(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            [
                "TARGETS", "GTK_TEXT_BUFFER_CONTENTS", "x-kde-passwordManagerHint",
                "_JAVA_DATAFLAVOR:java.lang.String", "STRING", "COMPOUND_TEXT",
                "text/_moz_htmlcontext", "text/plain;charset=ISO-8859-1",
                "UTF8_STRING", "text/plain;charset=utf-8",
            ],
            {
                "STRING": FakeSelectionData(b"", length=-1),
                "COMPOUND_TEXT": FakeSelectionData(b"", length=-1),
                "text/_moz_htmlcontext": FakeSelectionData(b"", length=-1),
                "text/plain;charset=ISO-8859-1": FakeSelectionData(b"", length=-1),
                "UTF8_STRING": FakeSelectionData("سلام".encode("utf-8")),
                "text/plain;charset=utf-8": FakeSelectionData("سلام".encode("utf-8"), data_type="text/plain;charset=utf-8"),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)
        self.assertIn(x.intern_atom("UTF8_STRING"), backup.values)
        self.assertNotIn("GTK_TEXT_BUFFER_CONTENTS", clip.requested)
        self.assertNotIn("x-kde-passwordManagerHint", clip.requested)
        self.assertNotIn("_JAVA_DATAFLAVOR:java.lang.String", clip.requested)

    def test_refused_utf8_fails_closed(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "UTF8_STRING", "STRING"],
            {
                "UTF8_STRING": FakeSelectionData(b"", length=-1),
                "STRING": FakeSelectionData(b"fallback", data_type="STRING"),
            },
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertTrue(backup.failed)
        self.assertEqual(backup.fail_reason, "size:UTF8_STRING=-1")

    def test_async_pending_state_until_all_callbacks_complete(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "UTF8_STRING", "text/plain"],
            {
                "UTF8_STRING": FakeSelectionData(b"hello"),
                "text/plain": FakeSelectionData(b"hello", data_type="text/plain"),
            },
            defer=True,
        )
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertFalse(backup.failed)
        clip.pump_one()  # _targets
        self.assertFalse(backup.ready)
        self.assertFalse(backup.failed)
        clip.pump_one()  # UTF8_STRING
        self.assertFalse(backup.ready)
        self.assertFalse(backup.failed)
        clip.pump_one()  # text/plain
        self.assertTrue(backup.ready)
        self.assertFalse(backup.failed)

    def test_compound_offer_fails_if_project_target_refused(self):
        x = FakeDisplay()
        clip = FakeClipboard(
            ["TARGETS", "image/png", "application/x-test-project"],
            {
                "image/png": FakeSelectionData(fake_png(), data_type="image/png"),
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

    def test_unknown_non_mime_target_reports_reason(self):
        x = FakeDisplay()
        clip = FakeClipboard(["TARGETS", "CUSTOM_OPAQUE_TARGET"], {})
        backup = ClipboardBackup(clip, x, owner=123)
        self.assertFalse(backup.ready)
        self.assertTrue(backup.failed)
        self.assertEqual(backup.fail_reason, "unsafe-targets:CUSTOM_OPAQUE_TARGET")


if __name__ == "__main__":
    unittest.main()
