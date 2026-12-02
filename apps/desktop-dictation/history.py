#!/usr/bin/python3
"""Persistent dictation prompt history with weekly pruning and a GTK viewer."""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import time

DATA_DIR = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "desktop-dictation"
DEFAULT_HISTORY_PATH = DATA_DIR / "history.json"
MAX_ENTRIES = 100
RETENTION_SECONDS = 7 * 24 * 60 * 60  # Prune entries older than 7 days.


class DictationHistory:
    """Stores up to MAX_ENTRIES recent dictation transcripts, pruned weekly."""

    def __init__(self, path=None, max_entries=MAX_ENTRIES, retention_seconds=RETENTION_SECONDS):
        self.path = Path(path) if path is not None else DEFAULT_HISTORY_PATH
        self.max_entries = max_entries
        self.retention_seconds = retention_seconds

    def _prune(self, entries, now):
        cutoff = now - self.retention_seconds
        fresh = [
            entry for entry in entries
            if isinstance(entry, dict)
            and isinstance(entry.get("text"), str)
            and entry["text"]
            and isinstance(entry.get("ts"), (int, float))
            and entry["ts"] >= cutoff
        ]
        fresh.sort(key=lambda item: item["ts"], reverse=True)
        return fresh[:self.max_entries]

    def load(self, now=None):
        now = time.time() if now is None else now
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        return self._prune(raw, now)

    def _write_atomic(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".history-", suffix=".tmp", dir=self.path.parent)
        tmp_path = Path(tmp_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(entries, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def record(self, text, app="", outcome="pasted", now=None):
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        now = time.time() if now is None else now
        entries = self.load(now=now)
        entry = {
            "ts": round(now, 3),
            "iso": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"),
            "text": cleaned,
            "app": app or "",
            "outcome": outcome or "pasted",
        }
        entries.insert(0, entry)
        entries = self._prune(entries, now)
        self._write_atomic(entries)
        return entry

    def prune(self, now=None):
        now = time.time() if now is None else now
        if not self.path.exists():
            return 0
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(raw, list):
            return 0
        pruned = self._prune(raw, now)
        removed = len(raw) - len(pruned)
        if removed > 0:
            self._write_atomic(pruned)
        return removed


def _format_age(ts, now):
    delta = max(0, int(now - ts))
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


def run_gui(history):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk, Pango

    entries = history.load()
    now = time.time()

    window = Gtk.Window(title="Dictation History")
    window.set_default_size(640, 520)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.connect("destroy", Gtk.main_quit)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.set_margin_start(12)
    root.set_margin_end(12)
    root.set_margin_top(12)
    root.set_margin_bottom(12)
    window.add(root)

    header = Gtk.Box(spacing=8)
    search = Gtk.SearchEntry()
    search.set_placeholder_text(f"Filter {len(entries)} recent voice prompts (last 7 days)…")
    count_label = Gtk.Label(label=f"{len(entries)} saved")
    header.pack_start(search, True, True, 0)
    header.pack_end(count_label, False, False, 0)
    root.pack_start(header, False, False, 0)

    status = Gtk.Label(label="Click Copy to copy a prompt (window closes once clipboard is verified).", xalign=0)
    root.pack_start(status, False, False, 0)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    listbox = Gtk.ListBox()
    listbox.set_selection_mode(Gtk.SelectionMode.NONE)
    scrolled.add(listbox)
    root.pack_start(scrolled, True, True, 0)

    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)

    def copy_and_verify(text):
        clipboard.set_text(text, -1)
        clipboard.store()
        Gdk.Display.get_default().flush()
        if clipboard.wait_for_text() == text:
            window.destroy()
        else:
            status.set_text("Could not verify clipboard copy. Try again.")

    rows = []
    for entry in entries:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        prompt_label = Gtk.Label(label=entry["text"], xalign=0)
        prompt_label.set_line_wrap(True)
        prompt_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        prompt_label.set_max_width_chars(65)
        prompt_label.set_selectable(True)

        meta_parts = [_format_age(entry["ts"], now), entry.get("iso", "")]
        if entry.get("app"):
            meta_parts.append(entry["app"])
        if entry.get("outcome"):
            meta_parts.append(entry["outcome"])
        meta_label = Gtk.Label(label=" · ".join(p for p in meta_parts if p), xalign=0)
        meta_label.set_opacity(0.65)

        text_col.pack_start(prompt_label, False, False, 0)
        text_col.pack_start(meta_label, False, False, 0)

        copy_btn = Gtk.Button.new_with_label("Copy")
        copy_btn.set_valign(Gtk.Align.CENTER)
        copy_btn.connect("clicked", lambda _btn, t=entry["text"]: copy_and_verify(t))

        box.pack_start(text_col, True, True, 0)
        box.pack_end(copy_btn, False, False, 0)
        row.add(box)
        listbox.add(row)
        rows.append((row, entry["text"].casefold(), (entry.get("app") or "").casefold()))

    def on_search_changed(entry_widget):
        query = entry_widget.get_text().strip().casefold()
        visible = 0
        for row, text_cf, app_cf in rows:
            show = not query or query in text_cf or query in app_cf
            row.set_visible(show)
            if show:
                visible += 1
        count_label.set_text(f"{visible} shown")

    search.connect("search-changed", on_search_changed)
    window.connect("key-press-event", lambda _w, ev: window.destroy() if ev.keyval == Gdk.KEY_Escape else None)
    window.show_all()
    Gtk.main()


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    history = DictationHistory()
    if "--prune" in args:
        removed = history.prune()
        print(f"Pruned {removed} expired history entries.")
        return 0
    if "--json" in args:
        print(json.dumps(history.load(), indent=2, ensure_ascii=False))
        return 0
    if "--gui" in args:
        run_gui(history)
        return 0
    entries = history.load()
    if not entries:
        print("No recent dictation prompts (last 7 days).")
        return 0
    for idx, entry in enumerate(entries, 1):
        meta = f"[{idx}] {entry.get('iso', '')}"
        if entry.get("app"):
            meta += f" ({entry['app']})"
        print(f"{meta}\n  {entry['text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
