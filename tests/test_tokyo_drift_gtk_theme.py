"""Verify Tokyo-Drift-Glass GTK3/GTK4 theme priority and DING transparency."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
THEME_SRC = ROOT / ".themes/Tokyo-Drift-Glass"
PALETTE_CSS = ROOT / ".config/gtk-tokyo-drift/gtk4-libadwaita-palette.css"
APPLY_SCRIPT = ROOT / "scripts/apply-tokyo-drift-desktop"
POP_GTK3_RESOURCE = Path("/usr/share/themes/Pop/gtk-3.0/gtk.gresource")
POP_GTK4_RESOURCE = Path("/usr/share/themes/Pop/gtk-4.0/gtk.gresource")
DING_STYLESHEET = Path("/usr/share/gnome-shell/extensions/ding@rastersoft.com/stylesheet.css")


def _stage_theme(base_dir: Path) -> Path:
    theme_dir = base_dir / "themes/Tokyo-Drift-Glass"
    (theme_dir / "gtk-3.0").mkdir(parents=True)
    (theme_dir / "gtk-4.0").mkdir(parents=True)
    shutil.copy2(THEME_SRC / "index.theme", theme_dir / "index.theme")
    for rel in ("gtk-3.0/gtk.css", "gtk-3.0/gtk-dark.css", "gtk-4.0/gtk.css", "gtk-4.0/gtk-dark.css"):
        shutil.copy2(THEME_SRC / rel, theme_dir / rel)
    if POP_GTK3_RESOURCE.exists():
        shutil.copy2(POP_GTK3_RESOURCE, theme_dir / "gtk-3.0/gtk.gresource")
    if POP_GTK4_RESOURCE.exists():
        shutil.copy2(POP_GTK4_RESOURCE, theme_dir / "gtk-4.0/gtk.gresource")
    return theme_dir


def _run_gtk_probe(script: str, env_overrides: dict[str, str]) -> dict:
    env = os.environ.copy()
    env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class TokyoDriftGtkThemeTests(unittest.TestCase):
    def test_libadwaita_palette_has_no_selector_rules(self):
        text = PALETTE_CSS.read_text()
        stripped = []
        in_comment = False
        for line in text.splitlines():
            s = line.strip()
            if "/*" in s:
                in_comment = True
            if not in_comment and s:
                stripped.append(s)
            if "*/" in s:
                in_comment = False
        self.assertTrue(stripped, "palette CSS must define Tokyo Drift color tokens")
        for line in stripped:
            self.assertTrue(
                line.startswith("@define-color "),
                f"GTK4 user CSS must contain only @define-color tokens, found: {line}",
            )
            self.assertNotIn("{", line)
            self.assertNotIn("}", line)

    @unittest.skipUnless(POP_GTK3_RESOURCE.exists() and os.environ.get("DISPLAY"), "requires Pop GTK3 theme and DISPLAY")
    def test_gtk3_theme_preserves_ding_and_popup_transparency_while_styling_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _stage_theme(root)
            cfg = root / "config"
            cfg.mkdir()

            ding_css = (
                DING_STYLESHEET.read_text()
                if DING_STYLESHEET.exists()
                else "window.desktopwindow { background-color: rgba(0, 0, 0, 0); }\n"
            )
            probe = f"""
import json, gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk

try:
    gi.require_version("Handy", "1")
    from gi.repository import Handy
    Handy.init()
except Exception:
    pass

errors = []
check_provider = Gtk.CssProvider()
check_provider.connect("parsing-error", lambda p, s, e: errors.append(e.message))
check_provider.load_from_path({str(root / "themes/Tokyo-Drift-Glass/gtk-3.0/gtk.css")!r})

ding_provider = Gtk.CssProvider()
ding_provider.load_from_data({ding_css.encode()!r})
Gtk.StyleContext.add_provider_for_screen(
    Gdk.Screen.get_default(), ding_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
)

def rgba(ctx, state):
    c = ctx.get_background_color(state)
    return [round(c.red * 255), round(c.green * 255), round(c.blue * 255), round(c.alpha, 3)]

results = {{"parse_errors": errors}}
for name, cls in [
    ("window", []),
    ("desktopwindow", ["desktopwindow"]),
    ("popup", ["popup"]),
    ("csd", ["csd"]),
]:
    w = Gtk.Window()
    sc = w.get_style_context()
    for cl in cls:
        sc.add_class(cl)
    results[name + "_normal"] = rgba(sc, Gtk.StateFlags.NORMAL)
    results[name + "_backdrop"] = rgba(sc, Gtk.StateFlags.BACKDROP)

dialog = Gtk.Dialog()
results["dialog_normal"] = rgba(dialog.get_style_context(), Gtk.StateFlags.NORMAL)
results["dialog_backdrop"] = rgba(dialog.get_style_context(), Gtk.StateFlags.BACKDROP)

win = Gtk.Window()
hb = Gtk.HeaderBar()
win.set_titlebar(hb)
box = Gtk.Box()
win.add(box)
sidebar = Gtk.StackSidebar()
box.add(sidebar)
lb = Gtk.ListBox()
lb.get_style_context().add_class("content")
row = Gtk.ListBoxRow()
lb.add(row)
box.add(lb)
btn = Gtk.Button(label="Button")
box.add(btn)
sbtn = Gtk.Button(label="Action")
sbtn.get_style_context().add_class("suggested-action")
box.add(sbtn)
sw = Gtk.Switch()
box.add(sw)
entry = Gtk.Entry()
box.add(entry)
pop = Gtk.Popover()
menu = Gtk.Menu()

results["headerbar"] = rgba(hb.get_style_context(), Gtk.StateFlags.NORMAL)
results["sidebar"] = rgba(sidebar.get_style_context(), Gtk.StateFlags.NORMAL)
results["list_row"] = rgba(row.get_style_context(), Gtk.StateFlags.NORMAL)
results["list_row_selected"] = rgba(row.get_style_context(), Gtk.StateFlags.SELECTED)
results["button"] = rgba(btn.get_style_context(), Gtk.StateFlags.NORMAL)
results["suggested_button"] = rgba(sbtn.get_style_context(), Gtk.StateFlags.NORMAL)
results["switch_off"] = rgba(sw.get_style_context(), Gtk.StateFlags.NORMAL)
results["switch_on"] = rgba(sw.get_style_context(), Gtk.StateFlags.CHECKED)
results["entry"] = rgba(entry.get_style_context(), Gtk.StateFlags.NORMAL)
results["popover"] = rgba(pop.get_style_context(), Gtk.StateFlags.NORMAL)
results["menu"] = rgba(menu.get_style_context(), Gtk.StateFlags.NORMAL)

print(json.dumps(results))
"""
            res = _run_gtk_probe(
                probe,
                {
                    "HOME": str(root),
                    "XDG_DATA_HOME": str(root),
                    "XDG_CONFIG_HOME": str(cfg),
                    "GTK_THEME": "Tokyo-Drift-Glass",
                },
            )

            self.assertEqual(res["parse_errors"], [])
            # DING desktop window and popup shells must stay completely transparent.
            self.assertEqual(res["desktopwindow_normal"][3], 0.0)
            self.assertEqual(res["desktopwindow_backdrop"][3], 0.0)
            self.assertEqual(res["popup_normal"][3], 0.0)
            self.assertEqual(res["popup_backdrop"][3], 0.0)

            # Regular windows, dialogs, and Tokyo Drift controls keep their exact palette.
            self.assertEqual(res["window_normal"], [26, 27, 38, 1.0])
            self.assertEqual(res["window_backdrop"], [26, 27, 38, 1.0])
            self.assertEqual(res["csd_normal"], [26, 27, 38, 1.0])
            self.assertEqual(res["dialog_normal"], [26, 27, 38, 1.0])
            self.assertEqual(res["dialog_backdrop"], [26, 27, 38, 1.0])
            self.assertEqual(res["headerbar"], [22, 23, 34, 1.0])
            self.assertEqual(res["sidebar"], [22, 23, 34, 1.0])
            self.assertEqual(res["list_row"], [31, 34, 51, 1.0])
            self.assertEqual(res["list_row_selected"], [38, 41, 61, 1.0])
            self.assertEqual(res["button"], [24, 26, 39, 1.0])
            self.assertEqual(res["suggested_button"], [122, 162, 247, 1.0])
            self.assertEqual(res["switch_off"], [43, 47, 69, 1.0])
            self.assertEqual(res["switch_on"], [122, 162, 247, 1.0])
            self.assertEqual(res["entry"], [24, 26, 39, 1.0])
            self.assertEqual(res["popover"], [26, 27, 38, 1.0])
            self.assertEqual(res["menu"], [26, 27, 38, 1.0])

    @unittest.skipUnless(POP_GTK4_RESOURCE.exists() and os.environ.get("DISPLAY"), "requires Pop GTK4 theme and DISPLAY")
    def test_gtk4_theme_and_palette_parse_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _stage_theme(root)
            cfg = root / "config"
            (cfg / "gtk-4.0").mkdir(parents=True)
            (cfg / "gtk-4.0/gtk.css").symlink_to(PALETTE_CSS)

            probe = f"""
import json, gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
Gtk.init()

# Creating the first window initializes GTK4's active theme and registers gtk.gresource.
w = Gtk.Window()
sc = w.get_style_context()

errors = []
for path in [{str(root / "themes/Tokyo-Drift-Glass/gtk-4.0/gtk.css")!r}, {str(PALETTE_CSS)!r}]:
    p = Gtk.CssProvider()
    p.connect("parsing-error", lambda prov, sec, err, src=path: errors.append(f"{{src}}: {{err.message}}"))
    p.load_from_path(path)

ok_bg, c_bg = sc.lookup_color("window_bg_color")
ok_acc, c_acc = sc.lookup_color("accent_color")
print(json.dumps({{
    "parse_errors": errors,
    "window_bg_color": [round(c_bg.red * 255), round(c_bg.green * 255), round(c_bg.blue * 255)] if ok_bg else None,
    "accent_color": [round(c_acc.red * 255), round(c_acc.green * 255), round(c_acc.blue * 255)] if ok_acc else None,
}}))
"""
            res = _run_gtk_probe(
                probe,
                {
                    "HOME": str(root),
                    "XDG_DATA_HOME": str(root),
                    "XDG_CONFIG_HOME": str(cfg),
                    "GTK_THEME": "Tokyo-Drift-Glass",
                },
            )
            self.assertEqual(res["parse_errors"], [])
            self.assertEqual(res["window_bg_color"], [26, 27, 38])
            self.assertEqual(res["accent_color"], [122, 162, 247])


class ApplyScriptTests(unittest.TestCase):
    def _make_stub_bin(self, bin_dir: Path, log_file: Path) -> None:
        bin_dir.mkdir(parents=True, exist_ok=True)
        stubs = {
            "dconf": f'#!/usr/bin/env bash\necho "dconf $*" >> "{log_file}"\n',
            "gnome-extensions": f'#!/usr/bin/env bash\necho "gnome-extensions $*" >> "{log_file}"\n',
            "flatpak": f'#!/usr/bin/env bash\necho "flatpak $*" >> "{log_file}"\n',
            "pgrep": f'#!/usr/bin/env bash\necho "pgrep $*" >> "{log_file}"\nexit 0\n',
            "pkill": f'#!/usr/bin/env bash\necho "pkill $*" >> "{log_file}"\n',
            "gsettings": (
                "#!/usr/bin/env bash\n"
                f'echo "gsettings $*" >> "{log_file}"\n'
                'if [[ "${1:-}" == "get" && "${2:-}" == "org.gnome.shell" && "${3:-}" == "enabled-extensions" ]]; then\n'
                '  echo "[\'ding@rastersoft.com\']"\n'
                "fi\n"
            ),
        }
        for name, body in stubs.items():
            path = bin_dir / name
            path.write_text(body)
            path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def test_apply_script_migrates_legacy_symlinks_and_is_idempotent(self):
        self.assertEqual(
            subprocess.run(["bash", "-n", str(APPLY_SCRIPT)], capture_output=True, text=True).returncode,
            0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            fake_bin = root / "bin"
            log_file = root / "commands.log"
            self._make_stub_bin(fake_bin, log_file)

            # Seed legacy state: symlinked ~/.themes/Tokyo-Drift-Glass and Priority-800 gtk-3.0/gtk.css
            (home / ".themes").mkdir(parents=True)
            (home / ".themes/Tokyo-Drift-Glass").symlink_to(THEME_SRC)
            (home / ".config/gtk-3.0").mkdir(parents=True)
            (home / ".config/gtk-3.0/gtk.css").symlink_to(ROOT / ".config/gtk-tokyo-drift/tokyo-drift.css")
            # Pretend blur-my-shell is already installed so the script does not hit the network.
            (home / ".local/share/gnome-shell/extensions/blur-my-shell@aunetx").mkdir(parents=True)

            env = os.environ.copy()
            env["HOME"] = str(home)
            env["DOTFILES"] = str(ROOT)
            env["PATH"] = f"{fake_bin}:{env['PATH']}"

            for _ in range(2):
                subprocess.run([str(APPLY_SCRIPT)], env=env, check=True, capture_output=True, text=True)

            theme_dir = home / ".themes/Tokyo-Drift-Glass"
            self.assertTrue(theme_dir.is_dir() and not theme_dir.is_symlink())
            self.assertTrue((theme_dir / "gnome-shell").is_symlink())
            self.assertEqual((theme_dir / "gnome-shell").resolve(), (THEME_SRC / "gnome-shell").resolve())
            self.assertTrue((theme_dir / "gtk-3.0/gtk.css").is_file())
            self.assertTrue((theme_dir / "gtk-4.0/gtk.css").is_file())
            if POP_GTK3_RESOURCE.exists():
                self.assertTrue((theme_dir / "gtk-3.0/gtk.gresource").is_file())
                self.assertFalse((THEME_SRC / "gtk-3.0/gtk.gresource").exists())

            self.assertFalse((home / ".config/gtk-3.0/gtk.css").exists())
            self.assertTrue((home / ".config/gtk-4.0/gtk.css").is_symlink())
            self.assertEqual((home / ".config/gtk-4.0/gtk.css").resolve(), PALETTE_CSS.resolve())

            commands = log_file.read_text()
            self.assertIn("gsettings set org.gnome.desktop.interface gtk-theme Tokyo-Drift-Glass", commands)
            self.assertIn("flatpak override --user --filesystem=", commands)
            self.assertIn("pkill -TERM -f /ding@rastersoft\\.com/ding\\.js", commands)

    def test_apply_script_preserves_unrelated_user_gtk3_css(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            fake_bin = root / "bin"
            log_file = root / "commands.log"
            self._make_stub_bin(fake_bin, log_file)

            (home / ".config/gtk-3.0").mkdir(parents=True)
            custom_css = home / ".config/gtk-3.0/gtk.css"
            custom_css.write_text("/* custom user tweak */\n")
            (home / ".local/share/gnome-shell/extensions/blur-my-shell@aunetx").mkdir(parents=True)

            env = os.environ.copy()
            env["HOME"] = str(home)
            env["DOTFILES"] = str(ROOT)
            env["PATH"] = f"{fake_bin}:{env['PATH']}"

            subprocess.run([str(APPLY_SCRIPT)], env=env, check=True, capture_output=True, text=True)
            self.assertEqual(custom_css.read_text(), "/* custom user tweak */\n")

    def test_restore_removes_tokyo_drift_symlinks_and_reloads_ding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            fake_bin = root / "bin"
            log_file = root / "commands.log"
            self._make_stub_bin(fake_bin, log_file)

            home.mkdir(parents=True)
            (home / "gnome-backup-before-tokyo-drift.dconf").write_text("[/]\n")
            (home / ".config/gtk-4.0").mkdir(parents=True)
            (home / ".config/gtk-4.0/gtk.css").symlink_to(PALETTE_CSS)

            env = os.environ.copy()
            env["HOME"] = str(home)
            env["DOTFILES"] = str(ROOT)
            env["PATH"] = f"{fake_bin}:{env['PATH']}"

            subprocess.run([str(APPLY_SCRIPT), "--restore"], env=env, check=True, capture_output=True, text=True)
            self.assertFalse((home / ".config/gtk-4.0/gtk.css").exists())
            commands = log_file.read_text()
            self.assertIn("dconf load /org/gnome/", commands)
            self.assertIn("flatpak override --user --nofilesystem=", commands)
            self.assertIn("pkill -TERM -f /ding@rastersoft\\.com/ding\\.js", commands)


if __name__ == "__main__":
    unittest.main()
