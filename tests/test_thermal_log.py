"""Check thermal-log storage, rotation and summaries against fixture rows."""

import gzip
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import runpy
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ThermalLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        os.environ["XDG_STATE_HOME"] = str(self.tmp)
        self.m = runpy.run_path(str(ROOT / "scripts/thermal-log"))
        g = self.m["iter_rows"].__globals__
        g["SHM"] = self.tmp / "shm.jsonl"
        g["NIGHTWATCH_LOG"] = self.tmp / "nightwatch.log"
        self.g = g

    def row(self, t, pkx, thr=0, sc=()):
        return {"t": t, "pk": pkx - 2, "pkx": pkx, "cx": pkx, "cl": "28", "nc": 50.0,
                "nx": 70.0, "busy": 40, "thr": thr, "sc": list(sc)}

    def test_flush_buffers_until_batch_and_mirrors_to_shm(self):
        w = self.m["Writer"]()
        now = int(time.time())
        for i in range(self.g["FLUSH_ROWS"] - 1):
            w.add(self.row(now + i, 70))
        self.assertFalse(self.g["LOG"].exists())
        self.assertEqual(len(list(self.m["iter_rows"](0))), self.g["FLUSH_ROWS"] - 1)
        w.add(self.row(now + 99, 70))
        self.assertTrue(self.g["LOG"].exists())
        self.assertFalse(self.g["SHM"].exists())
        self.assertEqual(len(list(self.m["iter_rows"](0))), self.g["FLUSH_ROWS"])

    def test_rotation_gzips_and_rows_stay_readable(self):
        self.g["ROTATE_BYTES"] = 200
        w = self.m["Writer"]()
        now = int(time.time())
        for i in range(25):
            w.add(self.row(now + i, 80), urgent=True)
        rotated = list(self.g["STATE_DIR"].glob("temps-*.jsonl.gz"))
        self.assertTrue(rotated)
        with gzip.open(rotated[0], "rt") as fh:
            json.loads(fh.readline())
        self.assertEqual(len(list(self.m["iter_rows"](0))), 25)

    def test_summary_counts_time_over_thresholds_and_throttle(self):
        now = int(time.time())
        rows = [self.row(now - 300 + 30 * i, v, thr=5)
                for i, v in enumerate([70, 86, 89, 92, 97, 99, 80, 75, 72, 71])]
        s = self.m["summarize"](rows)
        self.assertEqual(s["pkg_max_c"], 99)
        self.assertEqual(s["minutes_over"], {"85": 2.5, "88": 2.0, "91": 1.5, "96": 1.0})
        self.assertEqual(s["throttle_events"], 50)

    def test_peaks_merges_adjacent_rows_into_episodes(self):
        w = self.m["Writer"]()
        now = int(time.time()) - 1000
        temps = [80, 90, 93, 80, 80, 80, 89, 80]
        for i, v in enumerate(temps):
            w.add(self.row(now + 30 * i, v, thr=1, sc=["capped-heavy-1"]), urgent=True)
        out = io.StringIO()
        with redirect_stdout(out):
            self.m["main"](["peaks", "--since", "1h", "--over", "88", "--json"])
        episodes = json.loads(out.getvalue())
        self.assertEqual([e["max"] for e in episodes], [93, 89])
        self.assertEqual(episodes[0]["minutes"], 1.0)
        self.assertEqual(episodes[0]["jobs"], ["capped-heavy-1"])

    def test_nightwatch_pauses_are_reported(self):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 60))
        self.g["NIGHTWATCH_LOG"].write_text(
            f"{stamp} SOFT_PAUSE cpu=99.0 nvme_comp=43.85 paused\n"
            f"{stamp} SOFT_RESUME cpu=76.0 nvme_comp=43.85 resumed\n")
        events = self.m["nightwatch_events"](3600)
        self.assertEqual([(e["event"], e["cpu"]) for e in events], [("SOFT_PAUSE", 99.0)])

    def test_unwritable_log_degrades_without_raising(self):
        self.g["STATE_DIR"].mkdir(parents=True)
        self.g["LOG"].mkdir()  # a directory where the file should be
        w = self.m["Writer"]()
        w.add(self.row(int(time.time()), 70), urgent=True)
        self.assertTrue(w.degraded)
        self.assertEqual(len(w.buf), 1)


if __name__ == "__main__":
    unittest.main()
