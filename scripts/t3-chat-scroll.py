#!/usr/bin/python3
"""Scroll T3 Code's chat timeline while typing in the composer (X11, zero app patching).

Grabs Alt+K / Alt+J (smooth scroll) and Alt+Page_Up / Alt+Page_Down (page scroll)
with GrabModeSync:
- When T3 Code is NOT active: replays the key immediately to the active app (zero interference).
- When T3 Code IS active: swallows the key so nothing leaks into the composer, sends XTest
  wheel events to the conversation timeline area, and restores the pointer without stealing focus.
"""

from __future__ import annotations

import argparse
import logging
import os
import select
import signal
import sys
import time
from typing import Iterable, Optional, Sequence, Tuple

LOG = logging.getLogger("t3-chat-scroll")

# (keysym_name, x11_button, wheel_notches) — Button 4 = wheel up, Button 5 = wheel down
DEFAULT_BINDINGS: Tuple[Tuple[str, int, int], ...] = (
    ("k", 4, 4),
    ("j", 5, 4),
    ("Page_Up", 4, 10),
    ("Page_Down", 5, 10),
)


def is_t3code_class(wm_class: Optional[Sequence[str]]) -> bool:
    """Return True if an X11 WM_CLASS tuple belongs to T3 Code."""
    if not wm_class:
        return False
    for part in wm_class:
        if part and "t3code" in str(part).lower():
            return True
    return False


def compute_chat_target(root_x: int, root_y: int, width: int, height: int) -> Tuple[int, int]:
    """Return an (x, y) screen point reliably inside T3 Code's chat timeline.

    Avoids the left sidebar (up to ~300px), the top header (~70px), the bottom composer
    (~160-240px), and any open right panel (~45-50% right side).
    """
    if width <= 0 or height <= 0:
        return (root_x, root_y)
    # 36% of window width stays right of sidebar and left of an open right panel on wide screens,
    # clamped between min(340, 50% width) and 50% width so narrow popouts also stay centered.
    offset_x = min(max(340, int(width * 0.36)), int(width * 0.50))
    if width < 700:
        offset_x = int(width * 0.50)
    offset_y = max(80, min(int(height * 0.38), height - 180)) if height > 280 else int(height * 0.40)
    return (root_x + offset_x, root_y + offset_y)


def lock_modifier_variants(base_mod: int, lock_mask: int, numlock_mask: int) -> Tuple[int, ...]:
    """Return all 4 CapsLock/NumLock combinations for an X11 passive key grab."""
    return (
        base_mod,
        base_mod | lock_mask,
        base_mod | numlock_mask,
        base_mod | lock_mask | numlock_mask,
    )


def get_window_title(d, win, net_wm_name) -> str:
    """Return the active window's UTF-8 title, or empty string."""
    from Xlib import X

    try:
        prop = win.get_full_property(net_wm_name, X.AnyPropertyType)
        if prop and prop.value:
            val = prop.value
            return val.decode("utf-8", "ignore") if isinstance(val, (bytes, bytearray)) else str(val)
        name = win.get_wm_name()
        if isinstance(name, (bytes, bytearray)):
            return name.decode("utf-8", "ignore")
        return str(name or "")
    except Exception:
        return ""


def get_active_window_info(d, root, net_active_window, net_wm_name=None):
    """Return (window, wm_class, (rx, ry, w, h), title) for the active X11 window, or None."""
    from Xlib import X

    prop = root.get_full_property(net_active_window, X.AnyPropertyType)
    if not prop or not prop.value:
        return None
    wid = int(prop.value[0])
    if wid == 0:
        return None
    win = d.create_resource_object("window", wid)
    try:
        wm_class = win.get_wm_class()
        geom = win.get_geometry()
        coords = root.translate_coords(win, 0, 0)
        title = get_window_title(d, win, net_wm_name) if net_wm_name is not None else ""
        return (win, wm_class, (coords.x, coords.y, geom.width, geom.height), title)
    except Exception:
        return None


def find_t3code_windows(d, root):
    """Read-only diagnostic helper: find all T3 Code windows and their computed scroll targets."""
    from Xlib import X

    net_client_list = d.intern_atom("_NET_CLIENT_LIST")
    prop = root.get_full_property(net_client_list, X.AnyPropertyType)
    found = []
    if not prop:
        return found
    for wid in prop.value:
        win = d.create_resource_object("window", int(wid))
        try:
            wm_class = win.get_wm_class()
            if is_t3code_class(wm_class):
                geom = win.get_geometry()
                coords = root.translate_coords(win, 0, 0)
                target = compute_chat_target(coords.x, coords.y, geom.width, geom.height)
                found.append((int(wid), wm_class, (coords.x, coords.y, geom.width, geom.height), target))
        except Exception:
            continue
    return found


def send_scroll_at(d, root, tx: int, ty: int, button: int, notches: int) -> None:
    """Warp pointer to (tx, ty), emit wheel clicks, and restore original pointer without stealing focus."""
    from Xlib import X
    from Xlib.ext import xtest

    ptr = root.query_pointer()
    ox, oy = ptr.root_x, ptr.root_y
    xtest.fake_input(d, X.MotionNotify, x=tx, y=ty)
    for _ in range(notches):
        xtest.fake_input(d, X.ButtonPress, button)
        xtest.fake_input(d, X.ButtonRelease, button)
    # Sync so the X server dispatches the wheel events at (tx, ty) before restoring pointer.
    d.sync()
    xtest.fake_input(d, X.MotionNotify, x=ox, y=oy)
    d.flush()


def run_check() -> int:
    from Xlib import XK, display

    d = display.Display()
    try:
        has_xtest = bool(d.has_extension("XTEST"))
        root = d.screen().root
        print(f"DISPLAY={os.environ.get('DISPLAY', '')} XTEST={has_xtest}")
        for keysym_name, btn, notches in DEFAULT_BINDINGS:
            ks = XK.string_to_keysym(keysym_name)
            kc = d.keysym_to_keycode(ks)
            direction = "up" if btn == 4 else "down"
            print(f"binding: Alt+{keysym_name} -> keycode={kc} scroll={direction} notches={notches}")
        wins = find_t3code_windows(d, root)
        if not wins:
            print("t3code_windows: none currently mapped")
        for wid, cls, rect, target in wins:
            print(f"t3code_window: wid={hex(wid)} class={cls} rect={rect} scroll_target={target}")
        return 0 if has_xtest else 1
    finally:
        d.close()


def run_daemon(bindings: Iterable[Tuple[str, int, int]] = DEFAULT_BINDINGS) -> int:
    from Xlib import X, XK, display

    d = display.Display()
    if not d.has_extension("XTEST"):
        LOG.error("X11 XTEST extension is required")
        return 1

    root = d.screen().root
    net_active_window = d.intern_atom("_NET_ACTIVE_WINDOW")
    net_wm_name = d.intern_atom("_NET_WM_NAME")

    # Resolve keycodes & grab with GrabModeSync across LockMask/Mod2Mask combinations.
    keycode_map: dict[int, Tuple[int, int, str]] = {}
    grabbed: list[Tuple[int, int]] = []
    for keysym_name, button, notches in bindings:
        ks = XK.string_to_keysym(keysym_name)
        kc = d.keysym_to_keycode(ks)
        if not kc:
            LOG.warning("Could not resolve keycode for keysym %s", keysym_name)
            continue
        keycode_map[kc] = (button, notches, keysym_name)
        for mod in lock_modifier_variants(X.Mod1Mask, X.LockMask, X.Mod2Mask):
            root.grab_key(kc, mod, True, X.GrabModeAsync, X.GrabModeSync)
            grabbed.append((kc, mod))
    d.sync()

    LOG.info(
        "Active on %s — grabbed %s (T3 Code only; replayed elsewhere)",
        os.environ.get("DISPLAY", ""),
        ", ".join(f"Alt+{name}" for _, _, name in keycode_map.values()),
    )

    running = True

    def _stop(_sig, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    last_err_at = 0.0
    fd = d.fileno()
    try:
        while running:
            if not d.pending_events():
                ready, _, _ = select.select([fd], [], [], 0.25)
                if not ready:
                    continue
                if not d.pending_events():
                    continue
            event = d.next_event()
            if event.type != X.KeyPress:
                continue

            action = keycode_map.get(event.detail)
            replayed = False
            try:
                if action is None:
                    d.allow_events(X.ReplayKeyboard, event.time)
                    d.flush()
                    replayed = True
                    continue

                info = get_active_window_info(d, root, net_active_window, net_wm_name)
                if info is None or not is_t3code_class(info[1]):
                    d.allow_events(X.ReplayKeyboard, event.time)
                    d.flush()
                    replayed = True
                    continue

                _, _, (rx, ry, w, h), title = info
                button, notches, keysym_name = action

                # When T3 Code Copy Mode is active ([COPY] title prefix), pass Alt+J/K
                # straight through to T3 Code so Copy Mode jumps 6 lines (Neovim parity).
                if title.startswith("[COPY]") and keysym_name in ("j", "k"):
                    d.allow_events(X.ReplayKeyboard, event.time)
                    d.flush()
                    replayed = True
                    continue

                # Active window is T3 Code (normal mode): swallow key and scroll chat timeline.
                d.allow_events(X.AsyncKeyboard, event.time)
                replayed = True
                send_scroll_at(d, root, *compute_chat_target(rx, ry, w, h), button, notches)
            except Exception as exc:
                if not replayed:
                    try:
                        d.allow_events(X.ReplayKeyboard, event.time)
                        d.flush()
                    except Exception:
                        pass
                now = time.monotonic()
                if now - last_err_at > 5.0:
                    LOG.warning("Scroll dispatch error: %s", exc)
                    last_err_at = now
    finally:
        for kc, mod in grabbed:
            try:
                root.ungrab_key(kc, mod)
            except Exception:
                pass
        try:
            d.sync()
            d.close()
        except Exception:
            pass
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Scroll T3 Code chat while typing in composer (X11).")
    parser.add_argument("--check", action="store_true", help="Read-only diagnostic check (no pointer movement).")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.check:
        return run_check()
    return run_daemon()


if __name__ == "__main__":
    raise SystemExit(main())
