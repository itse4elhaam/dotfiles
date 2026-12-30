import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "scripts/t3-apprun-env.bash"


@unittest.skipUnless(shutil.which("cc"), "native close-button helper needs cc")
class T3LauncherTests(unittest.TestCase):
    def test_launches_newest_appimage_with_urls_and_scoped_native_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            applications = home / "Applications"
            applications.mkdir()
            for version in ("0.1.9", "0.1.10"):
                app = applications / f"T3-Code-{version}-x86_64.AppImage"
                app.write_text(
                    "#!/usr/bin/python3\n"
                    "import json, os, sys\n"
                    "from pathlib import Path\n"
                    "Path(os.environ['HOME'], 'launch.json').write_text(json.dumps({"
                    "'app': sys.argv[0], 'args': sys.argv[1:], "
                    "'bash_env': os.environ.get('BASH_ENV'), "
                    "'modules': os.environ.get('GTK_MODULES'), "
                    "'launcher': os.environ.get('T3CODE_DESKTOP_LAUNCHER_PATH')}))\n"
                )
                app.chmod(0o755)
            env = dict(os.environ, HOME=directory, XDG_CACHE_HOME=str(home / "cache"),
                       GTK_MODULES="existing-module")
            subprocess.run([str(ROOT / "scripts/t3"), "t3code://test"], env=env,
                           check=True, capture_output=True, text=True)
            record = home / "launch.json"
            for _ in range(100):
                if record.exists():
                    break
                time.sleep(.01)
            launch = json.loads(record.read_text())
            self.assertTrue(launch["app"].endswith("T3-Code-0.1.10-x86_64.AppImage"))
            self.assertEqual(launch["args"], ["--no-sandbox", "--remote-debugging-port=9333", "t3code://test"])
            self.assertEqual(launch["bash_env"], str(HOOK))
            previous, module = launch["modules"].split(":", 1)
            self.assertEqual(previous, "existing-module")
            self.assertTrue(Path(module).is_file())
            self.assertEqual(launch["launcher"], str(home / ".local/bin/t3"))


class UpdaterRelaunchTests(unittest.TestCase):
    """T3's updater runs the new AppImage with no arguments, only the old environment."""

    def run_script(self, name, *args, **extra):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory, name)
            # Like electron-builder's AppRun: read "$@" first, exec from the EXIT trap.
            script.write_text('#!/usr/bin/env bash\nset -e\nargs=("$@")\n'
                              'trap \'exec "${0%/*}/t3code" "${args[@]}"\' EXIT\n')
            binary = Path(directory, "t3code")
            binary.write_text("#!/bin/sh\nfor arg; do echo \"$arg\"; done\n")
            script.chmod(0o755)
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("T3_CDP_PORT", "T3_CHAINED_BASH_ENV")}
            env.update(BASH_ENV=str(HOOK), **extra)
            result = subprocess.run(["bash", "-p", "-c", 'exec "$@"', str(script), str(script), *args],
                                    env=env, check=True, capture_output=True, text=True)
            self.assertEqual(result.stderr, "")
            return result.stdout.splitlines()

    def test_restores_the_debugging_port(self):
        self.assertEqual(self.run_script("AppRun"), ["--remote-debugging-port=9333"])
        self.assertEqual(self.run_script("AppRun", T3_CDP_PORT="9444"), ["--remote-debugging-port=9444"])

    def test_keeps_a_port_that_is_already_set(self):
        args = ["--no-sandbox", "--remote-debugging-port=9555"]
        self.assertEqual(self.run_script("AppRun", *args), args)

    def test_leaves_other_scripts_alone(self):
        self.assertEqual(self.run_script("other", "a b"), ["a b"])

    def test_still_sources_an_earlier_bash_env(self):
        with tempfile.NamedTemporaryFile("w", suffix=".bash") as earlier:
            earlier.write('set -- "$@" earlier\n')
            earlier.flush()
            self.assertEqual(self.run_script("other", T3_CHAINED_BASH_ENV=earlier.name), ["earlier"])


if __name__ == "__main__":
    unittest.main()
