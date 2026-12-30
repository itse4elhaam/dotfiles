"""Drive the Copy Mode injector against a private headless Chromium."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
PAGE = ("data:text/html,<title>t</title><div data-assistant-citation-source>"
        "<p style='margin-top:200px'>hello copy mode</p></div><textarea autofocus></textarea>")
# Uses the injector's own Node so the test needs no extra packages.
CLIENT = r"""
const [port, action] = process.argv.slice(2);
const pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(pages.find((p) => p.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let id = 0;
const send = (method, params = {}) => new Promise((r) => {
  const mine = ++id;
  const on = (e) => { const m = JSON.parse(e.data); if (m.id === mine) { ws.removeEventListener("message", on); r(m.result); } };
  ws.addEventListener("message", on);
  ws.send(JSON.stringify({ id: mine, method, params }));
});
if (action === "reload") await send("Page.reload");
if (action === "alt-v") for (const type of ["rawKeyDown", "keyUp"])
  await send("Input.dispatchKeyEvent", { type, modifiers: 1, key: "v", code: "KeyV", windowsVirtualKeyCode: 86 });
const { result } = await send("Runtime.evaluate", { returnByValue: true, expression:
  `({ installed: !!window.__t3CopyModeInstalled, active: !!document.documentElement?.classList.contains("t3-copy-mode-active"),
      hud: document.getElementById("t3-copy-mode-hud")?.textContent || "", version: window.testVersion || 0 })` });
console.log(JSON.stringify(result.value));
ws.close();
"""


def node():
    unit = (ROOT / "scripts/t3-copy-mode.service").read_text()
    path = unit.split("ExecStart=")[1].split()[0]
    return path if os.access(path, os.X_OK) else None


@unittest.skipUnless(CHROME and node(), "needs Chrome and the service's Node")
class CopyModeInjectorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.client = self.dir / "client.mjs"
        self.client.write_text(CLIENT)
        self.script = self.dir / "t3-copy-mode.js"
        shutil.copy(ROOT / "scripts/t3-copy-mode.js", self.script)
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        profile = self.dir / "profile"
        self.start([CHROME, "--headless=new", "--no-first-run", "--disable-gpu",
                    "--remote-debugging-port=0", f"--user-data-dir={profile}", PAGE], env)
        port_file = profile / "DevToolsActivePort"
        self.wait(port_file.exists)
        self.wait(lambda: port_file.read_text().strip())
        self.port = port_file.read_text().split()[0]
        self.start([node(), str(ROOT / "scripts/t3-copy-mode.mjs")],
                   dict(env, T3_CDP_PORT=self.port, T3_COPY_MODE_SCRIPT=str(self.script)))
        self.wait(lambda: self.page()["installed"])

    def start(self, command, env):
        process = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.terminate)

    def page(self, action="read"):
        return json.loads(subprocess.run([node(), str(self.client), self.port, action],
                                         check=True, capture_output=True, text=True, timeout=20).stdout)

    def wait(self, ready):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if ready():
                return
            time.sleep(.1)
        self.fail("timed out")

    def assert_alt_v_toggles(self):
        entered = self.page("alt-v")
        self.assertTrue(entered["active"])
        self.assertIn("COPY", entered["hud"])
        self.assertFalse(self.page("alt-v")["active"])

    def test_alt_v_survives_a_window_reload(self):
        self.assert_alt_v_toggles()
        self.page("reload")
        time.sleep(.5)
        self.wait(lambda: self.page()["installed"])
        self.assert_alt_v_toggles()

    def test_alt_v_survives_a_script_update(self):
        source = self.script.read_text().replace("(() => {", "(() => { window.testVersion = 2;", 1)
        self.script.write_text(source)
        self.wait(lambda: self.page()["version"] == 2)
        self.assert_alt_v_toggles()


if __name__ == "__main__":
    unittest.main()
