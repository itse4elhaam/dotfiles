"""scripts/notify-send: the DND shim. A stub stands in for the real binary and
for gsettings, so no test can put a notification on screen."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SHIM = REPO / "scripts" / "notify-send"
TOOLS = ("bash", "cut", "readlink", "printf", "cat")


class NotifySendDndTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="notify-dnd-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.calls = self.root / "calls.json"
        self.real = self.root / "real-notify-send"
        self.real.write_text(
            "#!/usr/bin/python3\nimport json, os, sys\n"
            "open(os.environ['CALLS'], 'w').write(json.dumps(sys.argv[1:]))\n")
        self.real.chmod(0o755)

    def gsettings(self, script):
        stub = self.bin / "gsettings"
        stub.write_text("#!/bin/bash\n" + script)
        stub.chmod(0o755)

    def run_shim(self, *args, dnd=None):
        env = {"PATH": str(self.bin), "CALLS": str(self.calls),
               "NOTIFY_SEND_REAL": str(self.real)}
        if dnd is not None:
            env["NOTIFY_DND"] = dnd
        subprocess.run([str(SHIM), *args], env=env, check=True, timeout=10)
        return json.loads(self.calls.read_text())

    def test_dnd_off_passes_arguments_through(self):
        args = ["-u", "critical", "-h", "string:sound-name:bell", "Title", "Body"]
        self.assertEqual(self.run_shim(*args, dnd="off"), args)

    def test_dnd_on_downgrades_every_urgency_form(self):
        got = self.run_shim("-u", "critical", "--urgency=critical", "-ucritical",
                            "--urgency", "critical", "-u", "low", "T", "B", dnd="on")
        self.assertEqual(got, ["--hint=byte:suppress-sound:1",
                               "-u", "normal", "--urgency=normal", "-unormal",
                               "--urgency", "normal", "-u", "low", "T", "B"])

    def test_dnd_on_rewrites_urgency_hints_and_drops_sound(self):
        got = self.run_shim("-h", "byte:urgency:2", "--hint=int:urgency:2",
                            "-h", "byte:urgency:0", "-h", "string:sound-name:bell",
                            "--hint=string:sound-file:/x.oga", "-hstring:x-foo:bar",
                            "T", dnd="on")
        self.assertEqual(got, ["--hint=byte:suppress-sound:1",
                               "-h", "byte:urgency:1", "--hint=int:urgency:1",
                               "-h", "byte:urgency:0", "-hstring:x-foo:bar", "T"])

    def test_dnd_on_leaves_option_values_and_body_alone(self):
        got = self.run_shim("-a", "critical", "-t", "5000", "critical", "--", "-u", dnd="on")
        self.assertEqual(got, ["--hint=byte:suppress-sound:1",
                               "-a", "critical", "-t", "5000", "critical", "--", "-u"])

    def test_reads_dnd_from_gsettings(self):
        self.gsettings('echo false\n')
        self.assertEqual(self.run_shim("-u", "critical", "T")[1:3], ["-u", "normal"])
        self.gsettings('echo true\n')
        self.assertEqual(self.run_shim("-u", "critical", "T"), ["-u", "critical", "T"])

    def test_unreadable_dnd_state_counts_as_on(self):
        self.gsettings('exit 1\n')
        self.assertEqual(self.run_shim("-u", "critical", "T")[1:3], ["-u", "normal"])

    @unittest.skipUnless(Path("/usr/bin/notify-send").exists(), "needs notify-send")
    def test_real_binary_accepts_the_added_hint(self):
        """The real notify-send exits on a hint type it doesn't know, losing the
        notification. A dead bus address keeps this one off the screen."""
        env = {"PATH": str(self.bin), "NOTIFY_DND": "on", "NOTIFY_SEND_REAL": "/usr/bin/notify-send",
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"}
        result = subprocess.run([str(SHIM), "T"], env=env, capture_output=True, text=True, timeout=10)
        self.assertNotIn("Invalid hint", result.stderr)
        self.assertIn("connect", result.stderr)

    def test_refuses_to_exec_itself(self):
        env = {"PATH": str(self.bin), "NOTIFY_SEND_REAL": str(SHIM), "NOTIFY_DND": "off"}
        result = subprocess.run([str(SHIM), "T"], env=env, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
