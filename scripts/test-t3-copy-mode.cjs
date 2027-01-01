// Run with Node and Playwright + Chromium available on NODE_PATH.
// This fixture has no T3 connection and never reads or writes the clipboard.
const assert = require("node:assert/strict");
const path = require("node:path");
const { test } = require("node:test");
const { chromium } = require("playwright");

for (const shortcut of ["Alt+v", "Alt+["]) {
  test(shortcut + " navigates rendered lines and preserves the composer", async t => {
    const browser = await chromium.launch({ args: ["--mute-audio"] });
    t.after(() => browser.close());
    const page = await browser.newPage();
    await page.setContent(`
      <style>
        body { padding: 90px; font: 16px/24px monospace }
        table { table-layout: fixed; width: 480px }
        th, td { padding: 8px; text-align: left }
      </style>
      <main data-assistant-citation-source>
        <p>Before</p>
        <div class="chat-markdown-table-container" style="overflow:auto">
          <table>
            <thead><tr><th>Area</th><th>Details</th><th>State</th></tr></thead>
            <tbody>
              <tr><td>Alpha</td><td>Check <b>this</b> wrapped text before shipping</td><td>Ready</td></tr>
              <tr><td>Beta</td><td></td><td>Done</td></tr>
            </tbody>
          </table>
          <button>Copy table</button>
        </div>
        <p>After</p>
      </main>
      <textarea>draft</textarea>
      <script>
        const composer = document.querySelector("textarea");
        composer.focus();
        window.addEventListener("keydown", event => {
          if (event.key.length === 1 && !event.altKey && !event.target.closest("[data-keybinding-capture]")) {
            composer.value += event.key;
          }
        }, true);
      </script>
    `);
    const inject = () => page.addScriptTag({ path: path.join(__dirname, "t3-copy-mode.js") });
    await inject();
    await inject(); // hot reload must leave a single handler
    const press = async (...keys) => {
      for (const key of keys) await page.keyboard.press(key);
    };
    const focus = () => page.evaluate(() => {
      const n = getSelection().focusNode;
      return (n.parentElement.closest("td, th") || n).textContent;
    });
    const top = () => page.locator("#t3-copy-mode-caret").evaluate(el => parseFloat(el.style.top));
    await press(shortcut, "g", "g", "j");
    assert.equal(await focus(), "Area");
    await press("2", "j");
    assert.equal(await focus(), "Beta");
    await press("j");
    assert.equal(await focus(), "After");
    await press("k", "k", "Tab", "Tab");
    assert.equal(await focus(), "Ready");
    await press("Shift+Tab");
    const first = await top();
    await press("j");
    assert.ok(await top() > first);
    assert.match(await focus(), /^Check/);
    await press("k");
    assert.equal(await top(), first);
    await press("v", "Tab");
    assert.match(await page.evaluate(() => getSelection().toString()), /before shipping/);
    await press("Escape", "Escape");
    assert.ok(await page.locator("textarea").evaluate(el => el === document.activeElement));
    await press(shortcut, "g", "g", "j", "j", "Tab");
    for (let i = 0; i < 8 && await focus(); i++) await press("j");
    assert.equal(await focus(), "");
    await press("Tab");
    assert.equal(await focus(), "Done");
    await press(shortcut);
    await press(shortcut, "g", "g", "j", "j", "v", "w", "q");
    await page.getByText(/ACTION UNAVAILABLE/).waitFor({ timeout: 2000 });
    assert.equal(await page.evaluate(() => getSelection().toString().trim()), "Alpha");
    await page.evaluate(() => {
      const toolbar = document.createElement("div");
      toolbar.role = "toolbar";
      toolbar.innerHTML = '<button data-assistant-cite-action="enabled">Cite</button>';
      toolbar.firstChild.onclick = () => { document.title = getSelection().toString().trim(); };
      document.body.append(toolbar);
    });
    await press("Enter");
    await page.waitForFunction(() => document.title === "Alpha", null, { timeout: 2000 });
    assert.equal(await page.locator("textarea").inputValue(), "draft");
    assert.equal(await page.locator(".t3-copy-mode-active").count(), 0);
  });
}
