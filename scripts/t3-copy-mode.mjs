#!/usr/bin/env node
/**
 * Zero-dependency CDP injector daemon with automatic hot-reload for T3 Code Copy Mode.
 * Watches Electron's --remote-debugging-port (default 9333) AND watches t3-copy-mode.js
 * on disk so edits take effect live in every open T3 Code window with zero restart.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.T3_CDP_PORT || 9333);
const SCRIPT_PATH = process.env.T3_COPY_MODE_SCRIPT || path.join(__dirname, "t3-copy-mode.js");
const ONCE = process.argv.includes("--once");
const CHECK = process.argv.includes("--check");

let copyModeSource = "";
let scriptVersion = 0;
let lastMtimeMs = 0;

function loadScriptIfChanged() {
  try {
    const st = fs.statSync(SCRIPT_PATH);
    if (st.mtimeMs !== lastMtimeMs || !copyModeSource) {
      copyModeSource = fs.readFileSync(SCRIPT_PATH, "utf8");
      lastMtimeMs = st.mtimeMs;
      scriptVersion += 1;
      return true;
    }
  } catch (err) {
    console.error(`[t3-copy-mode] failed to read ${SCRIPT_PATH}:`, err.message || err);
  }
  return false;
}

loadScriptIfChanged();

// One CDP session stays open per window. A reload keeps the target's id and URL,
// so its DOMContentLoaded event is the only sign that Copy Mode has to go back in.
const sessions = new Map(); // targetId -> { inject, close }

function openSession(target) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    const pending = new Map();
    let nextId = 1;
    const send = (method, params = {}) => new Promise((done, fail) => {
      const id = nextId++;
      const timer = setTimeout(() => {
        pending.delete(id);
        fail(new Error(`${method} timed out`));
      }, 5000);
      pending.set(id, { done, fail, timer });
      ws.send(JSON.stringify({ id, method, params }));
    });
    const inject = async (reason) => {
      const version = scriptVersion;
      // While the document is still loading, leave it to the DOMContentLoaded event.
      const expression = `document.readyState === "loading" ? "waiting-for-page" : ${copyModeSource}`;
      const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, returnByValue: true });
      if (exceptionDetails) {
        throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
      }
      console.log(`[t3-copy-mode] v${version} injected into ${target.title || target.url} (${reason}): ${JSON.stringify(result?.value)}`);
    };
    const session = { inject, close: () => ws.close() };
    const connectTimer = setTimeout(() => {
      ws.close();
      reject(new Error("CDP connect timeout"));
    }, 5000);

    ws.addEventListener("open", async () => {
      clearTimeout(connectTimer);
      try {
        await send("Page.enable");
        resolve(session);
      } catch (err) {
        ws.close();
        reject(err);
      }
    });
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.method === "Page.domContentEventFired") {
        inject("page load").catch((err) => {
          console.error(`[t3-copy-mode] inject failed for ${target.id}:`, err.message || err);
          ws.close(); // The next poll reconnects and retries.
        });
        return;
      }
      const call = pending.get(msg.id);
      if (!call) return;
      pending.delete(msg.id);
      clearTimeout(call.timer);
      if (msg.error) call.fail(new Error(msg.error.message));
      else call.done(msg.result);
    });
    ws.addEventListener("error", () => reject(new Error("CDP connection failed")));
    ws.addEventListener("close", () => {
      clearTimeout(connectTimer);
      for (const { fail, timer } of pending.values()) {
        clearTimeout(timer);
        fail(new Error("CDP connection closed"));
      }
      pending.clear();
      if (sessions.get(target.id) === session) sessions.delete(target.id);
      reject(new Error("CDP connection closed"));
    });
  });
}

async function fetchPages() {
  const res = await fetch(`http://127.0.0.1:${PORT}/json`);
  if (!res.ok) return [];
  const targets = await res.json();
  return targets.filter((t) => t.type === "page" && t.webSocketDebuggerUrl && !t.url?.startsWith("devtools://"));
}

async function runCheck() {
  console.log(`T3_CDP_PORT=${PORT} SCRIPT=${SCRIPT_PATH}`);
  try {
    const pages = await fetchPages();
    console.log(`cdp_reachable=true pages=${pages.length}`);
    for (const p of pages) {
      console.log(`  page: id=${p.id} title=${JSON.stringify(p.title)} url=${p.url}`);
    }
    return 0;
  } catch (_) {
    console.log(`cdp_reachable=false (Alt+V is off: quit T3 Code fully and reopen it via ~/.local/bin/t3 to enable --remote-debugging-port=${PORT})`);
    return 0;
  }
}

let polling = false;
async function poll() {
  if (polling) return; // Overlapping polls would open two sessions per window.
  polling = true;
  try {
    if (loadScriptIfChanged() && sessions.size > 0) {
      console.log(`[t3-copy-mode] detected script update -> hot-reloading v${scriptVersion}`);
      for (const [id, session] of sessions) {
        await session.inject("script update").catch((err) => {
          console.error(`[t3-copy-mode] inject failed for ${id}:`, err.message || err);
        });
      }
    }
    let pages;
    try {
      pages = await fetchPages();
    } catch (_) {
      return; // T3 is closed or has no debugging port; --check tells which.
    }
    for (const target of pages) {
      if (sessions.has(target.id)) continue;
      let session;
      try {
        session = await openSession(target);
        sessions.set(target.id, session);
        await session.inject("connect");
      } catch (err) {
        console.error(`[t3-copy-mode] inject failed for ${target.id}:`, err.message || err);
        sessions.delete(target.id);
        session?.close();
      }
    }
  } finally {
    polling = false;
  }
}

if (CHECK) {
  process.exit(await runCheck());
} else if (ONCE) {
  await poll();
  process.exit(0);
} else {
  console.log(`[t3-copy-mode] watching CDP on http://127.0.0.1:${PORT} + hot-reloading ${SCRIPT_PATH}`);
  await poll();
  let debounce = null;
  try {
    fs.watch(path.dirname(SCRIPT_PATH), (_ev, filename) => {
      if (filename && filename !== path.basename(SCRIPT_PATH)) return;
      clearTimeout(debounce);
      debounce = setTimeout(() => { poll(); }, 120);
    });
  } catch (err) {
    console.warn(`[t3-copy-mode] fs.watch unavailable, using poll fallback:`, err.message || err);
  }
  setInterval(() => { poll(); }, 2000);
}
