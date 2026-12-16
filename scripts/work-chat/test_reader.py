import unittest
from unittest.mock import patch
import reader


class Scope(unittest.TestCase):
    @patch("reader.policy")
    def test_scope(self, policy):
        policy.read_text.return_value = '{"discord":{"1":"deny","2":"allow"}}'
        for title in ("TrueDevs", "Ops TRUE DEVS East", "x-true-devs"):
            self.assertTrue(reader.allowed("discord", "3", title))
            self.assertFalse(reader.allowed("discord", "1", title))
        self.assertTrue(reader.allowed("discord", "2", "Other"))
        self.assertFalse(reader.allowed("whatsapp", "2", "Other"))

    @patch("reader.get")
    def test_block_before_fetch(self, get):
        get.return_value = {"id": "456", "type": 0, "name": "general"}
        with self.assertRaises(ValueError):
            reader.history("456")
        get.assert_called_once_with("/channels/456")

    @patch("reader.get")
    def test_search(self, get):
        get.side_effect = [{"id": "456", "type": 0, "name": "truedevs-news"},
                           [{"author":{"username":"a"}, "content":"Hello", "timestamp":"now", "id":"1"}]]
        self.assertEqual(reader.history("456", query="HELLO")["messages"][0]["text"], "Hello")

    def test_expiry(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import time
        with TemporaryDirectory() as tmp, patch("reader.policy", Path(tmp) / "permissions.json"):
            folder = Path(tmp) / "once"
            folder.mkdir()
            (folder / "7").write_text(str(time.time() + 30))
            self.assertTrue(reader.allowed("discord", "7", "other"))
            (folder / "7").write_text("0")
            self.assertFalse(reader.allowed("discord", "7", "other"))
