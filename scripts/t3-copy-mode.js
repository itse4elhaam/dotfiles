(() => {
  if (typeof window.__t3CopyModeCleanup === "function") {
    window.__t3CopyModeCleanup();
  } else if (window.__t3CopyModeInstalled) {
    return "already-installed";
  }
  window.__t3CopyModeInstalled = true;

  const STYLE_ID = "t3-copy-mode-style";
  const HUD_ID = "t3-copy-mode-hud";
  const CARET_ID = "t3-copy-mode-caret";
  const ACTIVE_CLASS = "t3-copy-mode-active";
  const TITLE_PREFIX = "[COPY] ";

  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    html.${ACTIVE_CLASS} ::selection {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 26%, transparent) !important;
      color: inherit !important;
    }
    #${HUD_ID} {
      position: fixed;
      top: 12px;
      right: 16px;
      z-index: 2147483647;
      display: none;
      align-items: center;
      gap: 9px;
      padding: 6px 11px;
      border-radius: 9px;
      background: var(--popover, rgba(26, 27, 38, 0.90));
      border: 1px solid color-mix(in oklch, var(--primary, #7aa2f7) 22%, var(--border, rgba(255,255,255,0.08)));
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.36);
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 11.5px;
      color: var(--popover-foreground, #c0caf5);
      backdrop-filter: blur(14px);
      pointer-events: none;
      user-select: none;
    }
    #${HUD_ID}.active { display: flex; }
    #${HUD_ID} .badge {
      padding: 2px 7px;
      border-radius: 5px;
      font-weight: 600;
      letter-spacing: 0.04em;
      font-size: 10.5px;
      color: var(--primary-foreground, #1a1b26);
      background: var(--primary, #7aa2f7);
    }
    #${HUD_ID}.visual .badge {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 68%, #bb9af7);
      color: var(--primary-foreground, #1a1b26);
    }
    #${HUD_ID}.visual-line .badge {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 45%, #73daca);
      color: var(--primary-foreground, #1a1b26);
    }
    #${HUD_ID}.search .badge {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 60%, #7dcfff);
      color: var(--primary-foreground, #1a1b26);
    }
    #${HUD_ID} .hints {
      color: color-mix(in oklch, var(--muted-foreground, #a9b1d6) 68%, transparent);
      font-size: 11px;
    }
    #${HUD_ID} .hints b {
      color: var(--foreground, #c0caf5);
      font-weight: 600;
    }
    #${HUD_ID} .search-box {
      color: var(--primary, #7aa2f7);
      font-weight: 600;
    }
    #${CARET_ID} {
      position: fixed;
      z-index: 2147483646;
      display: none;
      width: 2.5px;
      min-height: 16px;
      background: var(--primary, #7aa2f7);
      border-radius: 2px;
      pointer-events: none;
      box-shadow: 0 0 0 1px color-mix(in oklch, var(--primary, #7aa2f7) 35%, transparent),
                  0 0 10px color-mix(in oklch, var(--primary, #7aa2f7) 45%, transparent);
      transition: top 25ms ease-out, left 25ms ease-out, height 25ms ease-out;
    }
    #${CARET_ID}.block {
      width: 8px;
      background: color-mix(in oklch, var(--primary, #7aa2f7) 38%, transparent);
      border: 1px solid color-mix(in oklch, var(--primary, #7aa2f7) 85%, transparent);
      box-shadow: 0 0 10px color-mix(in oklch, var(--primary, #7aa2f7) 30%, transparent);
    }
    #${CARET_ID}.active { display: block; }
    #${CARET_ID}.visual {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 68%, #bb9af7);
      border-color: color-mix(in oklch, var(--primary, #7aa2f7) 68%, #bb9af7);
      box-shadow: 0 0 10px color-mix(in oklch, #bb9af7 45%, transparent);
    }
    #${CARET_ID}.visual-line {
      background: color-mix(in oklch, var(--primary, #7aa2f7) 45%, #73daca);
      border-color: color-mix(in oklch, var(--primary, #7aa2f7) 45%, #73daca);
      box-shadow: 0 0 10px color-mix(in oklch, #73daca 40%, transparent);
    }
  `;
  document.documentElement.appendChild(style);

  const hud = document.createElement("div");
  hud.id = HUD_ID;
  // T3's window capture listener otherwise redirects the first motion to the draft.
  hud.tabIndex = -1;
  hud.setAttribute("data-keybinding-capture", "");
  document.documentElement.appendChild(hud);

  const caret = document.createElement("div");
  caret.id = CARET_ID;
  document.documentElement.appendChild(caret);

  let mode = "off"; // 'off' | 'normal' | 'visual' | 'visual-line' | 'search-fwd' | 'search-bwd'
  let searchQuery = "";
  let lastSearch = "";
  let lastSearchBackwards = false;
  let pendingOp = null; // 'f' | 'F' | 'g' | 'i' | 'a' | null
  let countBuf = "";
  let savedComposer = null;
  let toastTimer = null;
  let goalX = null;

  function setCopyTitle(active) {
    if (active) {
      if (!document.title.startsWith(TITLE_PREFIX)) {
        document.title = TITLE_PREFIX + document.title;
      }
    } else if (document.title.startsWith(TITLE_PREFIX)) {
      document.title = document.title.slice(TITLE_PREFIX.length);
    }
  }

  function escapeHtml(s) {
    return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function showToast(msg) {
    clearTimeout(toastTimer);
    hud.className = "active";
    hud.innerHTML = `<span class="badge">${escapeHtml(msg)}</span>`;
    toastTimer = setTimeout(() => {
      if (mode === "off") hud.className = "";
      else renderHud();
    }, 1000);
  }

  function renderHud() {
    if (mode === "off") {
      document.documentElement.classList.remove(ACTIVE_CLASS);
      setCopyTitle(false);
      hud.className = "";
      caret.className = "";
      return;
    }
    document.documentElement.classList.add(ACTIVE_CLASS);
    setCopyTitle(true);
    const pendingTag = (countBuf || pendingOp)
      ? ` · <b>${escapeHtml(countBuf + (pendingOp || ""))}…</b>`
      : "";
    if (mode === "search-fwd" || mode === "search-bwd") {
      const prefix = mode === "search-fwd" ? "/" : "?";
      hud.className = "active search";
      hud.innerHTML = `<span class="badge">SEARCH</span><span class="search-box">${prefix}${escapeHtml(searchQuery)}▋</span><span class="hints"><b>Enter</b> jump · <b>Esc</b> cancel</span>`;
    } else if (mode === "visual") {
      hud.className = "active visual";
      hud.innerHTML = `<span class="badge">VISUAL</span><span class="hints"><b>h/j/k/l</b> · <b>Alt+j/k</b> 6L · <b>i/a</b> obj (p/w/c/\`/&quot;) · <b>o</b> swap · <b>q/Enter</b> cite · <b>s</b> side · <b>y</b> yank${pendingTag}</span>`;
    } else if (mode === "visual-line") {
      hud.className = "active visual-line";
      hud.innerHTML = `<span class="badge">V-LINE</span><span class="hints"><b>j/k</b> · <b>Alt+j/k</b> 6L · <b>o</b> swap · <b>q/Enter</b> cite · <b>s</b> side · <b>y</b> yank${pendingTag}</span>`;
    } else {
      hud.className = "active";
      hud.innerHTML = `<span class="badge">COPY</span><span class="hints"><b>h/j/k/l</b> · <b>Tab/⇧Tab</b> cells · <b>{/}</b> para · <b>v/V</b> select · <b>/</b> search · <b>gf</b> open · <b>Esc</b> exit${pendingTag}</span>`;
    }
    updateCaretRect();
  }

  function notifyT3Selection() {
    document.dispatchEvent(new Event("selectionchange"));
  }

  function getFocusCaretRect() {
    const sel = window.getSelection();
    if (!sel || !sel.focusNode) return null;
    try {
      const r = document.createRange();
      const node = sel.focusNode;
      const maxLen = node.nodeType === Node.TEXT_NODE ? node.textContent.length : node.childNodes.length;
      const off = Math.max(0, Math.min(sel.focusOffset, maxLen));
      r.setStart(node, off);
      r.setEnd(node, Math.min(off + (node.nodeType === Node.TEXT_NODE && off < maxLen ? 1 : 0), maxLen));
      let rect = r.getBoundingClientRect();
      if ((!rect || (rect.width === 0 && rect.height === 0)) && off > 0) {
        r.setStart(node, off - 1);
        r.setEnd(node, off);
        rect = r.getBoundingClientRect();
      }
      if (!rect.height && node.matches?.("td, th")) return node.getBoundingClientRect();
      if ((!rect || rect.height === 0) && node.parentElement) {
        rect = node.parentElement.getBoundingClientRect();
      }
      return rect && rect.height > 0 ? rect : null;
    } catch (_) {
      return null;
    }
  }

  function updateCaretRect(scroll = true) {
    if (mode === "off") {
      caret.className = "";
      return;
    }
    const rect = getFocusCaretRect();
    if (!rect) {
      caret.className = "";
      return;
    }
    const isVisual = mode === "visual" || mode === "visual-line";
    caret.style.left = `${Math.max(0, rect.left)}px`;
    caret.style.top = `${Math.max(0, rect.top)}px`;
    caret.style.height = `${Math.max(15, rect.height)}px`;
    if (isVisual) {
      caret.style.width = "2.5px";
      caret.className = `active ${mode}`;
    } else {
      caret.style.width = `${Math.max(7, Math.min(11, rect.width || 8))}px`;
      caret.className = "active block";
    }
    const vh = window.innerHeight;
    if (scroll && (rect.top < 70 || rect.bottom > vh - 160 || rect.left < 0 || rect.right > innerWidth)) {
      const sel = window.getSelection();
      const node = sel?.focusNode;
      const el = node ? (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement) : null;
      el?.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
      requestAnimationFrame(() => updateCaretRect(false));
    }
  }

  function isInsideEditor(node) {
    if (!node) return false;
    const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    return !!el?.closest?.('[contenteditable="true"], textarea, input');
  }

  function findFirstTextIn(rootEl) {
    if (!rootEl) return null;
    const w = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        return n.textContent && n.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      },
    });
    return w.nextNode();
  }

  function findLastTextIn(rootEl) {
    if (!rootEl) return null;
    const w = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        return n.textContent && n.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      },
    });
    let last = null, n;
    while ((n = w.nextNode())) last = n;
    return last;
  }

  function findVisibleAssistantAnchor(which = "lastVisible") {
    const sources = [...document.querySelectorAll("[data-assistant-citation-source]")];
    const vh = window.innerHeight;
    if (sources.length > 0) {
      if (which === "first") return findFirstTextIn(sources[0]);
      if (which === "last") return findFirstTextIn(sources[sources.length - 1]);
      // Prefer the assistant message covering the center of the viewport (works on older scrolled messages!)
      const centerY = vh * 0.45;
      const visible = sources.filter((el) => {
        const r = el.getBoundingClientRect();
        return r.bottom > 70 && r.top < vh - 160 && r.height > 10;
      });
      if (visible.length) {
        const centered = visible.find((el) => {
          const r = el.getBoundingClientRect();
          return r.top <= centerY && r.bottom >= centerY;
        });
        const target = centered || visible.reduce((best, el) => {
          const rb = best.getBoundingClientRect();
          const re = el.getBoundingClientRect();
          const db = Math.abs((rb.top + rb.bottom) / 2 - centerY);
          const de = Math.abs((re.top + re.bottom) / 2 - centerY);
          return de < db ? el : best;
        });
        // Pick the text node closest to the viewport center inside this message
        const w = document.createTreeWalker(target, NodeFilter.SHOW_TEXT, {
          acceptNode(n) {
            return n.textContent && n.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
          },
        });
        let bestNode = null, bestDist = Infinity, tn;
        while ((tn = w.nextNode())) {
          const r = tn.parentElement?.getBoundingClientRect();
          if (!r || r.bottom < 70 || r.top > vh - 160) continue;
          const dist = Math.abs((r.top + r.bottom) / 2 - centerY);
          if (dist < bestDist) { bestDist = dist; bestNode = tn; }
        }
        return bestNode || findFirstTextIn(target);
      }
      return findFirstTextIn(sources[sources.length - 1]);
    }
    const vw = window.innerWidth;
    const minX = vw > 900 ? 260 : 40;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.textContent || !node.textContent.trim()) return NodeFilter.FILTER_REJECT;
        const p = node.parentElement;
        if (!p || p.closest(`[contenteditable="true"], textarea, input, #${HUD_ID}, #${CARET_ID}, nav, aside`)) {
          return NodeFilter.FILTER_REJECT;
        }
        const rect = p.getBoundingClientRect();
        if (rect.width < 10 || rect.height < 8) return NodeFilter.FILTER_REJECT;
        if (rect.left < minX || rect.bottom < 70 || rect.top > vh - 160) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let lastVisible = null;
    let n;
    while ((n = walker.nextNode())) lastVisible = n;
    return lastVisible;
  }

  function placeCaretAtNode(node) {
    const sel = window.getSelection();
    if (!node || !sel) return;
    sel.removeAllRanges();
    const range = document.createRange();
    const text = node.textContent || "";
    const firstNonSpace = text.search(/\S/);
    range.setStart(node, firstNonSpace >= 0 ? firstNonSpace : 0);
    range.collapse(true);
    sel.addRange(range);
    goalX = null;
    notifyT3Selection();
    updateCaretRect();
  }

  function enterCopyMode() {
    savedComposer = null;
    const active = document.activeElement;
    if (active && (active.isContentEditable || active.tagName === "TEXTAREA" || active.tagName === "INPUT")) {
      savedComposer = active;
      active.blur();
    }
    const anchor = findVisibleAssistantAnchor("lastVisible");
    mode = "normal";
    pendingOp = null;
    countBuf = "";
    goalX = null;
    renderHud();
    hud.focus({ preventScroll: true });
    if (anchor) {
      placeCaretAtNode(anchor);
      setTimeout(() => {
        if (mode !== "off") {
          const sel = window.getSelection();
          if (!sel?.focusNode || isInsideEditor(sel.focusNode)) placeCaretAtNode(anchor);
        }
      }, 30);
    }
    renderHud();
  }

  function exitCopyMode(clearSelection = true, restoreFocus = true) {
    mode = "off";
    searchQuery = "";
    pendingOp = null;
    countBuf = "";
    goalX = null;
    if (clearSelection) {
      try { window.getSelection()?.removeAllRanges(); } catch (_) {}
      notifyT3Selection();
    }
    renderHud();
    if (restoreFocus) {
      const target = savedComposer && document.contains(savedComposer)
        ? savedComposer
        : document.querySelector('[contenteditable="true"], textarea');
      if (target) target.focus({ preventScroll: true });
    }
  }

  function clickNativeSelectionMenu(kind) {
    const menu = document.querySelector('[data-assistant-cite-action="enabled"]')?.closest('[role="toolbar"]')
      || document.querySelector("[data-assistant-selection-menu]");
    if (!menu) return false;
    if (kind === "cite") {
      const btn = menu.querySelector('button[data-assistant-cite-action="enabled"]');
      if (btn) { btn.click(); return true; }
    } else if (kind === "side-chat") {
      const btn = [...menu.querySelectorAll("button")].find((b) =>
        (b.textContent || "").toLowerCase().includes("side chat")
      );
      if (btn && !btn.disabled) { btn.click(); return true; }
    } else if (kind === "read") {
      const btn = [...menu.querySelectorAll("button")].find((b) =>
        (b.textContent || "").toLowerCase().includes("read from here")
      );
      if (btn && !btn.disabled) { btn.click(); return true; }
    }
    return false;
  }

  function triggerNativeAction(kind) {
    const sel = window.getSelection();
    const selectedText = sel ? sel.toString().trim() : "";
    if (!selectedText) {
      showToast("NOTHING SELECTED");
      return;
    }
    notifyT3Selection();
    // The toolbar mounts asynchronously. Never emit a synthetic shortcut or
    // claim success when the selection was rejected (e.g. an oversized quote).
    const selection = sel.getRangeAt(0).cloneRange();
    let attempts = 0;
    function tryAction() {
      if (mode === "off" || !sel.rangeCount || !hud.isConnected) return;
      const current = sel.getRangeAt(0);
      if (current.compareBoundaryPoints(Range.START_TO_START, selection) ||
          current.compareBoundaryPoints(Range.END_TO_END, selection)) return;
      if (clickNativeSelectionMenu(kind)) {
        exitCopyMode(false, false);
      } else if (++attempts < 10) {
        requestAnimationFrame(tryAction);
      } else {
        showToast("ACTION UNAVAILABLE · ESC BACK");
      }
    }
    requestAnimationFrame(tryAction);
  }

  function triggerYank() {
    const sel = window.getSelection();
    const text = sel ? sel.toString() : "";
    if (text) navigator.clipboard?.writeText(text).catch(() => {});
    exitCopyMode(true, true);
    showToast(text ? "YANKED ✓" : "EMPTY");
  }

  function selectElementContents(el) {
    const sel = window.getSelection();
    if (!el || !sel) return false;
    const r = document.createRange();
    r.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(r);
    goalX = null;
    notifyT3Selection();
    updateCaretRect();
    return true;
  }

  function selectTextObject(kind, around = false) {
    const sel = window.getSelection();
    if (!sel || !sel.focusNode) return false;
    const node = sel.focusNode;
    const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    if (!el) return false;

    if (kind === "p") {
      const blk = el.closest("p, li, blockquote, h1, h2, h3, h4, h5, h6, td, th") || el;
      return selectElementContents(blk);
    }
    if (kind === "c") {
      const pre = el.closest("pre") || el.closest("[data-assistant-citation-source]")?.querySelector("pre") || el.closest("code");
      if (pre) return selectElementContents(pre);
      return false;
    }
    if (kind === "`") {
      const code = el.closest("code");
      if (code) return selectElementContents(code);
      // Fallback: backticks inside plain text
      return selectDelimitedText(node, sel.focusOffset, "`", "`", around);
    }
    if (kind === "w") {
      if (node.nodeType === Node.TEXT_NODE) {
        const text = node.textContent || "";
        let s = sel.focusOffset, e = sel.focusOffset;
        while (s > 0 && /\w/.test(text[s - 1])) s--;
        while (e < text.length && /\w/.test(text[e])) e++;
        if (e > s) {
          const r = document.createRange();
          r.setStart(node, s);
          r.setEnd(node, e);
          sel.removeAllRanges();
          sel.addRange(r);
          notifyT3Selection();
          updateCaretRect();
          return true;
        }
      }
      return false;
    }
    const pairs = {
      '"': ['"', '"'],
      "'": ["'", "'"],
      "(": ["(", ")"], ")": ["(", ")"],
      "[": ["[", "]"], "]": ["[", "]"],
      "{": ["{", "}"], "}": ["{", "}"],
    };
    if (pairs[kind]) {
      return selectDelimitedText(node, sel.focusOffset, pairs[kind][0], pairs[kind][1], around);
    }
    return false;
  }

  function selectDelimitedText(node, offset, openCh, closeCh, around) {
    const sel = window.getSelection();
    if (!sel || node.nodeType !== Node.TEXT_NODE) return false;
    const text = node.textContent || "";
    const left = text.lastIndexOf(openCh, Math.max(0, offset));
    const right = left !== -1 ? text.indexOf(closeCh, Math.max(offset, left + 1)) : -1;
    if (left === -1 || right === -1) return false;
    const r = document.createRange();
    r.setStart(node, around ? left : left + 1);
    r.setEnd(node, around ? right + 1 : right);
    sel.removeAllRanges();
    sel.addRange(r);
    notifyT3Selection();
    updateCaretRect();
    return true;
  }

  function jumpParagraph(dir) {
    const sel = window.getSelection();
    if (!sel || !sel.focusNode) return;
    const curEl = sel.focusNode.nodeType === 1 ? sel.focusNode : sel.focusNode.parentElement;
    const blocks = [...document.querySelectorAll("[data-assistant-citation-source] p, [data-assistant-citation-source] li, [data-assistant-citation-source] pre, [data-assistant-citation-source] h1, [data-assistant-citation-source] h2, [data-assistant-citation-source] h3")];
    if (!blocks.length) return;
    const curBlock = curEl?.closest("p, li, pre, h1, h2, h3");
    let idx = blocks.indexOf(curBlock);
    if (idx === -1) idx = dir > 0 ? 0 : blocks.length - 1;
    else idx = Math.max(0, Math.min(blocks.length - 1, idx + dir));
    const targetNode = findFirstTextIn(blocks[idx]);
    if (!targetNode) return;
    if (mode === "visual" || mode === "visual-line") {
      sel.extend(targetNode, 0);
      notifyT3Selection();
      updateCaretRect();
    } else {
      placeCaretAtNode(targetNode);
    }
  }

  function openLinkUnderCaret() {
    const sel = window.getSelection();
    if (!sel || !sel.focusNode) return;
    const el = sel.focusNode.nodeType === 1 ? sel.focusNode : sel.focusNode.parentElement;
    const link = el?.closest("a, button");
    if (link) {
      exitCopyMode(true, false);
      link.click();
      showToast("OPENED LINK ✓");
    } else {
      showToast("NO LINK UNDER CARET");
    }
  }

  function runSearch(query, backwards = false) {
    if (!query) return false;
    lastSearch = query;
    lastSearchBackwards = backwards;
    goalX = null;
    const found = window.find(query, false, backwards, true, false, false, false);
    if (found) {
      const sel = window.getSelection();
      if (sel && sel.rangeCount > 0 && mode !== "visual" && mode !== "visual-line") {
        sel.collapseToStart();
      }
      notifyT3Selection();
      updateCaretRect();
    }
    return found;
  }

  function findCharOnLine(ch, backwards) {
    const sel = window.getSelection();
    if (!sel || !sel.focusNode || sel.focusNode.nodeType !== Node.TEXT_NODE) return;
    const text = sel.focusNode.textContent || "";
    const cur = sel.focusOffset;
    const idx = backwards ? text.lastIndexOf(ch, Math.max(0, cur - 1)) : text.indexOf(ch, cur + 1);
    if (idx === -1) return;
    goalX = null;
    if (mode === "visual" || mode === "visual-line") {
      sel.extend(sel.focusNode, idx + (backwards ? 0 : 1));
    } else {
      sel.collapse(sel.focusNode, idx);
    }
    notifyT3Selection();
    updateCaretRect();
  }

  function swapSelectionEnds() {
    const sel = window.getSelection();
    if (!sel || !sel.anchorNode || !sel.focusNode) return;
    const aNode = sel.anchorNode, aOff = sel.anchorOffset;
    const fNode = sel.focusNode, fOff = sel.focusOffset;
    sel.setBaseAndExtent(fNode, fOff, aNode, aOff);
    goalX = null;
    notifyT3Selection();
    updateCaretRect();
  }

  function caretPointInChat(x, y) {
    if (y < 40 || y > window.innerHeight - 130) return null;
    const r = document.caretRangeFromPoint ? document.caretRangeFromPoint(x, y) : null;
    if (!r || !r.startContainer) return null;
    if (isInsideEditor(r.startContainer)) return null;
    const el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    if (!el || el.closest(`#${HUD_ID}, #${CARET_ID}, [data-assistant-selection-menu], nav, aside`)) return null;
    return r;
  }

  function cellAt(node) {
    return (node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement)?.closest("th, td");
  }

  function land(sel, alter, node, offset) {
    if (alter === "extend") sel.extend(node, offset);
    else sel.collapse(node, offset);
  }

  // Walk the rendered lines of one cell, including runs split by inline markup.
  // Native line movement treats T3's scroll wrapper as a separate caret stop.
  function cellLine(cell, sign, from, x) {
    const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    let best = null;
    for (let node; (node = walker.nextNode());) {
      range.selectNodeContents(node);
      for (const rect of range.getClientRects()) {
        if (!rect.width) continue;
        const y = rect.top + rect.height / 2;
        if (from && sign * (y - from.top - from.height / 2) < from.height / 2) continue;
        const distance = Math.max(rect.left - x, x - rect.right, 0);
        if (!best || sign * (y - best.y) < -5 ||
            (Math.abs(y - best.y) <= 5 && distance < best.distance)) {
          best = { node, rect, y, distance };
        }
      }
    }
    if (!best) return from ? null : [cell, 0];
    const { node, rect, y } = best;
    const hit = document.caretRangeFromPoint(Math.max(rect.left + 1, Math.min(rect.right - 1, x)), y);
    if (hit && cell.contains(hit.startContainer)) return [hit.startContainer, hit.startOffset];
    return [node, sign > 0 ? 0 : node.length];
  }

  function stepCell(sel, sign, alter, horizontal = false) {
    const cell = cellAt(sel.focusNode);
    if (!cell) return false;
    const table = cell.closest("table");
    const row = cell.parentElement;
    const x = goalX ?? cell.getBoundingClientRect().left;
    if (!horizontal) {
      const line = cellLine(cell, sign, getFocusCaretRect(), x);
      if (line) {
        land(sel, alter, ...line);
        return true;
      }
    }
    const nextRow = table.rows[row.rowIndex + sign];
    const target = horizontal
      ? row.cells[cell.cellIndex + sign] || nextRow?.cells[sign > 0 ? 0 : nextRow.cells.length - 1]
      : nextRow?.cells[cell.cellIndex];
    if (target) {
      if (horizontal) land(sel, alter, findFirstTextIn(target) || target, 0);
      else land(sel, alter, ...cellLine(target, sign, null, x));
      return true;
    }
    const source = table.closest("[data-assistant-citation-source]");
    if (!source) return false;
    const walker = document.createTreeWalker(source, NodeFilter.SHOW_TEXT);
    const wrapper = table.closest(".chat-markdown-table-container") || table;
    walker.currentNode = wrapper;
    if (sign > 0) {
      while (walker.currentNode.lastChild) walker.currentNode = walker.currentNode.lastChild;
    }
    for (let node; (node = sign > 0 ? walker.nextNode() : walker.previousNode());) {
      if (table.contains(node) || !node.textContent.trim() || node.parentElement.closest("button")) continue;
      land(sel, alter, node, sign > 0 ? 0 : node.length);
      return true;
    }
    return false;
  }

  function stepVerticalOnce(sel, dir, alter) {
    const prevNode = sel.focusNode;
    const prevOff = sel.focusOffset;
    const beforeRect = getFocusCaretRect();
    if (beforeRect && goalX === null) {
      goalX = beforeRect.left + Math.min(4, beforeRect.width / 2);
    }

    const sign = dir === "backward" ? -1 : 1;
    const curEl = prevNode?.nodeType === Node.ELEMENT_NODE ? prevNode : prevNode?.parentElement;
    const curMsg = curEl?.closest("[data-assistant-citation-source]");
    if (stepCell(sel, sign, alter)) return;
    if (!cellAt(prevNode)) sel.modify(alter, dir, "line");

    // Chromium enters the last cell from below, even at the left margin.
    const focus = sel.focusNode;
    const el = focus?.nodeType === Node.ELEMENT_NODE ? focus : focus?.parentElement;
    const table = el?.closest("table") || el?.closest(".chat-markdown-table-container")?.querySelector("table");
    if (table?.rows.length && !cellAt(prevNode)) {
      const row = table.rows[sign > 0 ? 0 : table.rows.length - 1];
      const cells = [...row.cells];
      const cell = cells.find(c => c.getBoundingClientRect().right >= goalX) || cells.at(-1);
      land(sel, alter, ...cellLine(cell, sign, null, goalX));
      return;
    }

    const afterRect = getFocusCaretRect();
    const movedNode = sel.focusNode !== prevNode || sel.focusOffset !== prevOff;
    const movedLine = beforeRect && afterRect && (
      dir === "backward" ? afterRect.top < beforeRect.top - 3 : afterRect.top > beforeRect.top + 3
    );
    if (movedNode && movedLine && !isInsideEditor(sel.focusNode) && (!curMsg || curMsg.contains(sel.focusNode))) {
      return;
    }

    land(sel, alter, prevNode, prevOff);
    if (!beforeRect) return;
    const lineH = Math.max(18, beforeRect.height || 22);
    const baseY = dir === "backward" ? beforeRect.top : beforeRect.bottom;
    const targetX = goalX ?? (beforeRect.left + 4);

    const yMults = [0.6, 1.15, 1.75, 2.5, 3.5, 5.0, 7.0];
    const xTries = [targetX, beforeRect.left + 4, Math.max(300, targetX - 60)];
    for (const m of cellAt(prevNode) ? [] : yMults) {
      const py = baseY + sign * lineH * m;
      for (const px of xTries) {
        const r = caretPointInChat(px, py);
        if (!r || (curMsg && !curMsg.contains(r.startContainer))) continue;
        if (r.startContainer === prevNode && r.startOffset === prevOff) continue;
        const probeRect = r.getBoundingClientRect();
        if (probeRect && probeRect.height > 0) {
          const okDir = dir === "backward"
            ? probeRect.top < beforeRect.top - 3
            : probeRect.top > beforeRect.top + 3;
          if (!okDir) continue;
        }
        if (alter === "extend") {
          sel.extend(r.startContainer, r.startOffset);
        } else {
          sel.collapse(r.startContainer, r.startOffset);
        }
        return;
      }
    }

    // If we hit the top/bottom edge of an assistant message, cross cleanly into the
    // previous/next assistant message in the thread (works across all older turns!).
    const allMsgs = [...document.querySelectorAll("[data-assistant-citation-source]")];
    if (curMsg && allMsgs.length > 1) {
      const idx = allMsgs.indexOf(curMsg);
      const nextIdx = dir === "backward" ? idx - 1 : idx + 1;
      if (nextIdx >= 0 && nextIdx < allMsgs.length) {
        const nextMsg = allMsgs[nextIdx];
        const targetNode = dir === "backward" ? findLastTextIn(nextMsg) : findFirstTextIn(nextMsg);
        if (targetNode) {
          const off = dir === "backward" ? Math.max(0, (targetNode.textContent || "").length - 1) : 0;
          if (alter === "extend") sel.extend(targetNode, off);
          else sel.collapse(targetNode, off);
          return;
        }
      }
    }
  }

  function move(direction, granularity, repeat = 1) {
    const sel = window.getSelection();
    if (!sel) return;
    if (!sel.focusNode || isInsideEditor(sel.focusNode)) {
      const anchor = findVisibleAssistantAnchor("lastVisible");
      if (anchor) placeCaretAtNode(anchor);
    }
    const alter = mode === "visual" || mode === "visual-line" ? "extend" : "move";
    if (granularity === "line") {
      for (let i = 0; i < repeat; i++) {
        const node = sel.focusNode, offset = sel.focusOffset;
        stepVerticalOnce(sel, direction, alter);
        if (sel.focusNode === node && sel.focusOffset === offset) break;
      }
    } else {
      goalX = null;
      for (let i = 0; i < repeat; i++) {
        sel.modify(alter, direction, granularity);
      }
    }
    notifyT3Selection();
    updateCaretRect();
  }

  function consumeCount(fallback = 1) {
    const n = countBuf ? Math.min(50, Math.max(1, parseInt(countBuf, 10))) : fallback;
    countBuf = "";
    return n;
  }

  const onKeyDown = (e) => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && (e.code === "KeyV" || e.code === "BracketLeft")) {
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      if (e.repeat) return;
      if (mode === "off") enterCopyMode();
      else exitCopyMode(true, true);
      return;
    }

    if (mode === "off") return;

    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();

    // Alt+J / Alt+K inside Copy Mode -> 6 lines down / up (matches Neovim <A-j>/<A-k>)
    if (e.altKey && !e.ctrlKey && !e.metaKey) {
      if (e.code === "KeyJ" || e.key === "j" || e.key === "J") {
        move("forward", "line", 6 * consumeCount(1));
        return;
      }
      if (e.code === "KeyK" || e.key === "k" || e.key === "K") {
        move("backward", "line", 6 * consumeCount(1));
        return;
      }
      return;
    }

    if (mode === "search-fwd" || mode === "search-bwd") {
      if (e.key === "Escape") {
        mode = "normal";
        searchQuery = "";
        renderHud();
      } else if (e.key === "Enter") {
        const q = searchQuery;
        const bwd = mode === "search-bwd";
        mode = "normal";
        searchQuery = "";
        runSearch(q, bwd);
        renderHud();
      } else if (e.key === "Backspace") {
        searchQuery = searchQuery.slice(0, -1);
        renderHud();
      } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
        searchQuery += e.key;
        renderHud();
      }
      return;
    }

    if (pendingOp) {
      const op = pendingOp;
      pendingOp = null;
      if (e.key === "Escape") {
        renderHud();
        return;
      }
      if (op === "f" || op === "F") {
        if (e.key.length === 1) findCharOnLine(e.key, op === "F");
      } else if (op === "g") {
        if (e.key === "g") placeCaretAtNode(findVisibleAssistantAnchor("first"));
        else if (e.key === "f") openLinkUnderCaret();
      } else if (op === "i" || op === "a") {
        if (selectTextObject(e.key, op === "a")) {
          mode = "visual";
        }
      }
      renderHud();
      return;
    }

    if (e.key === "Escape") {
      countBuf = "";
      if (mode === "visual" || mode === "visual-line") {
        const sel = window.getSelection();
        if (sel && sel.rangeCount > 0) sel.collapseToEnd();
        mode = "normal";
        goalX = null;
        notifyT3Selection();
        renderHud();
      } else {
        exitCopyMode(true, true);
      }
      return;
    }

    if (e.ctrlKey && !e.altKey && !e.metaKey) {
      if (e.key === "u" || e.key === "U") { move("backward", "line", 8 * consumeCount(1)); return; }
      if (e.key === "d" || e.key === "D") { move("forward", "line", 8 * consumeCount(1)); return; }
      if (e.key === "b" || e.key === "B") { move("backward", "line", 18 * consumeCount(1)); return; }
      if (e.key === "f" || e.key === "F") { move("forward", "line", 18 * consumeCount(1)); return; }
    }

    // Numeric count prefix (1-9, or 0 if already building a count)
    if (!e.ctrlKey && !e.metaKey && !e.altKey && /^[0-9]$/.test(e.key)) {
      if (e.key !== "0" || countBuf.length > 0) {
        countBuf = (countBuf + e.key).slice(0, 2);
        renderHud();
        return;
      }
    }

    switch (e.key) {
      case "Tab": {
        const sel = window.getSelection();
        goalX = null;
        const alter = mode.startsWith("visual") ? "extend" : "move";
        for (let i = consumeCount(); i > 0; i--) {
          if (!stepCell(sel, e.shiftKey ? -1 : 1, alter, true)) break;
        }
        notifyT3Selection();
        renderHud();
        break;
      }
      case "h": case "ArrowLeft":  move("backward", "character", consumeCount(1)); break;
      case "l": case "ArrowRight": move("forward", "character", consumeCount(1)); break;
      case "j": case "ArrowDown":  move("forward", "line", consumeCount(1)); break;
      case "k": case "ArrowUp":    move("backward", "line", consumeCount(1)); break;
      case "w": case "W": move("forward", "word", consumeCount(1)); break;
      case "b": case "B": move("backward", "word", consumeCount(1)); break;
      case "e": case "E": move("forward", "word", consumeCount(1)); break;
      case "0": case "^": countBuf = ""; move("backward", "lineboundary"); break;
      case "$": countBuf = ""; move("forward", "lineboundary"); break;
      case "{": countBuf = ""; jumpParagraph(-1); break;
      case "}": countBuf = ""; jumpParagraph(1); break;
      case "g": countBuf = ""; pendingOp = "g"; renderHud(); break;
      case "G": countBuf = ""; placeCaretAtNode(findVisibleAssistantAnchor("last")); break;
      case "f": countBuf = ""; pendingOp = "f"; renderHud(); break;
      case "F": countBuf = ""; pendingOp = "F"; renderHud(); break;
      case "i":
        if (mode === "visual" || mode === "visual-line") {
          countBuf = ""; pendingOp = "i"; renderHud();
        }
        break;
      case "a":
        if (mode === "visual" || mode === "visual-line") {
          countBuf = ""; pendingOp = "a"; renderHud();
        }
        break;
      case "o":
        countBuf = "";
        if (mode === "visual" || mode === "visual-line") swapSelectionEnds();
        break;
      case "v":
      case " ": {
        countBuf = "";
        if (mode === "visual") {
          window.getSelection()?.collapseToEnd();
          mode = "normal";
          notifyT3Selection();
        } else {
          mode = "visual";
        }
        renderHud();
        break;
      }
      case "V": {
        countBuf = "";
        const sel = window.getSelection();
        if (mode === "visual-line") {
          sel?.collapseToEnd();
          mode = "normal";
        } else {
          mode = "visual-line";
          if (sel) {
            sel.modify("move", "backward", "lineboundary");
            sel.modify("extend", "forward", "lineboundary");
          }
        }
        notifyT3Selection();
        renderHud();
        break;
      }
      case "/": countBuf = ""; mode = "search-fwd"; searchQuery = ""; renderHud(); break;
      case "?": countBuf = ""; mode = "search-bwd"; searchQuery = ""; renderHud(); break;
      case "n": countBuf = ""; if (lastSearch) runSearch(lastSearch, lastSearchBackwards); break;
      case "N": countBuf = ""; if (lastSearch) runSearch(lastSearch, !lastSearchBackwards); break;
      case "q":
      case "Enter":
        countBuf = "";
        triggerNativeAction("cite");
        break;
      case "s":
        countBuf = "";
        triggerNativeAction("side-chat");
        break;
      case "r":
        countBuf = "";
        triggerNativeAction("read");
        break;
      case "y":
        countBuf = "";
        triggerYank();
        break;
    }
  };
  window.addEventListener("keydown", onKeyDown, true);

  window.__t3CopyModeCleanup = () => {
    window.removeEventListener("keydown", onKeyDown, true);
    document.documentElement.classList.remove(ACTIVE_CLASS);
    setCopyTitle(false);
    style.remove();
    hud.remove();
    caret.remove();
    window.__t3CopyModeInstalled = false;
    delete window.__t3CopyModeCleanup;
  };

  return "installed";
})();
