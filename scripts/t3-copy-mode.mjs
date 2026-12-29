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

const injectedTargets = new Map(); // targetId -> { wsUrl, version }

async function injectTarget(target, forceReinject = false) {
  const wsUrl = target.webSocketDebuggerUrl;
  if (!wsUrl) return null;
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let nextId = 1;
    const send = (method, params = {}) => {
      const id = nextId++;
      ws.send(JSON.stringify({ id, method, params }));
      return id;
    };
    let evalId = null;
    const timer = setTimeout(() => {
      try { ws.close(); } catch (_) {}
      reject(new Error("CDP inject timeout"));
    }, 5000);

    ws.addEventListener("open", () => {
      send("Page.enable");
      send("Page.addScriptToEvaluateOnNewDocument", { source: copyModeSource });
      const expr = forceReinject
        ? `if (typeof window.__t3CopyModeCleanup === "function") window.__t3CopyModeCleanup();\n${copyModeSource}`
        : copyModeSource;
      evalId = send("Runtime.evaluate", { expression: expr, returnByValue: true });
    });
    ws.addEventListener("message", (ev) => {
      try {
        const msg = JSON.parse(String(ev.data));
        if (msg.id === evalId) {
          clearTimeout(timer);
          console.log(`[t3-copy-mode] v${scriptVersion} injected into ${target.title || target.url}: ${JSON.stringify(msg.result?.result?.value)}`);
          ws.close();
          resolve(msg.result?.result?.value);
        }
      } catch (err) {
        clearTimeout(timer);
        ws.close();
        reject(err);
      }
    });
    ws.addEventListener("error", (err) => {
      clearTimeout(timer);
      reject(err);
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
    console.log(`cdp_reachable=false (launch T3 Code via ~/.local/bin/t3 to enable --remote-debugging-port=${PORT})`);
    return 0;
  }
}

async function poll(force = false) {
  if (loadScriptIfChanged()) {
    console.log(`[t3-copy-mode] detected script update -> hot-reloading v${scriptVersion}`);
    force = true;
  }
  try {
    const pages = await fetchPages();
    const liveIds = new Set(pages.map((p) => p.id));
    for (const id of [...injectedTargets.keys()]) {
      if (!liveIds.has(id)) injectedTargets.delete(id);
    }
    for (const t of pages) {
      const prev = injectedTargets.get(t.id);
      const needsInject = ONCE || force || !prev || prev.wsUrl !== t.webSocketDebuggerUrl || prev.version !== scriptVersion;
      if (!needsInject) continue;
      try {
        await injectTarget(t, Boolean(prev) || force);
        injectedTargets.set(t.id, { wsUrl: t.webSocketDebuggerUrl, version: scriptVersion });
      } catch (err) {
        console.error(`[t3-copy-mode] inject failed for ${t.id}:`, err.message || err);
      }
    }
  } catch (_) {
    if (injectedTargets.size > 0) injectedTargets.clear();
  }
}

if (CHECK) {
  process.exit(await runCheck());
} else if (ONCE) {
  await poll(true);
  process.exit(0);
} else {
  console.log(`[t3-copy-mode] watching CDP on http://127.0.0.1:${PORT} + hot-reloading ${SCRIPT_PATH}`);
  await poll(false);
  let debounce = null;
  try {
    fs.watch(path.dirname(SCRIPT_PATH), (_ev, filename) => {
      if (filename && filename !== path.basename(SCRIPT_PATH)) return;
      clearTimeout(debounce);
      debounce = setTimeout(() => { poll(false); }, 120);
    });
  } catch (err) {
    console.warn(`[t3-copy-mode] fs.watch unavailable, using poll fallback:`, err.message || err);
  }
  setInterval(() => { poll(false); }, 2000);
}
