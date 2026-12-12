from __future__ import annotations

import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
GNOME_SHELL_CSS = REPO_ROOT / ".themes" / "Tokyo-Drift-Glass" / "gnome-shell" / "gnome-shell.css"


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _parse_rules(css: str) -> list[tuple[list[str], dict[str, str]]]:
    cleaned = _strip_comments(css)
    rules: list[tuple[list[str], dict[str, str]]] = []
    for match in re.finditer(r"([^{}@]+)\{([^{}]*)\}", cleaned):
        selectors = [
            " ".join(sel.split())
            for sel in match.group(1).split(",")
            if sel.strip()
        ]
        declarations: dict[str, str] = {}
        for decl in match.group(2).split(";"):
            if ":" not in decl:
                continue
            prop, val = decl.split(":", 1)
            declarations[prop.strip().lower()] = " ".join(val.split())
        rules.append((selectors, declarations))
    return rules


def _declarations_for(css: str, selector: str) -> dict[str, str]:
    merged: dict[str, str] = {}
    for selectors, declarations in _parse_rules(css):
        if selector in selectors:
            merged.update(declarations)
    return merged


def _top_spacing_px(value: str) -> float:
    tokens = value.split()
    if not tokens:
        return 0.0
    top = tokens[0]
    if top == "0":
        return 0.0
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)px", top)
    if not match:
        raise AssertionError(f"Unexpected length token: {top!r}")
    return float(match.group(1))


class TokyoDriftGnomeShellThemeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.css = GNOME_SHELL_CSS.read_text(encoding="utf-8")

    def test_panel_has_zero_top_margin_and_padding(self) -> None:
        panel = _declarations_for(self.css, "#panel")
        self.assertEqual(_top_spacing_px(panel.get("margin", "0")), 0.0)
        self.assertEqual(_top_spacing_px(panel.get("margin-top", "0")), 0.0)
        self.assertEqual(_top_spacing_px(panel.get("padding", "0")), 0.0)
        self.assertEqual(_top_spacing_px(panel.get("padding-top", "0")), 0.0)

    def test_panel_button_has_zero_vertical_margin_for_fitts_edge_clickability(self) -> None:
        button = _declarations_for(self.css, "#panel .panel-button")
        self.assertEqual(_top_spacing_px(button.get("margin", "0")), 0.0)
        self.assertEqual(_top_spacing_px(button.get("margin-top", "0")), 0.0)
        self.assertEqual(_top_spacing_px(button.get("margin-bottom", "0")), 0.0)
        self.assertIn("transparent", button.get("border", ""))

    def test_panel_button_hover_and_active_use_inset_shadow_inside_transparent_border(self) -> None:
        hover = _declarations_for(self.css, "#panel .panel-button:hover")
        active = _declarations_for(self.css, "#panel .panel-button:active")
        self.assertEqual(hover.get("background-color"), "transparent")
        self.assertIn("inset", hover.get("box-shadow", ""))
        self.assertEqual(active.get("background-color"), "transparent")
        self.assertIn("inset", active.get("box-shadow", ""))

    def test_clock_display_inherits_panel_button_transparent_border(self) -> None:
        clock_display = _declarations_for(self.css, "#panel .panel-button.clock-display")
        self.assertNotEqual(clock_display.get("border"), "none")

    def test_space_bar_container_has_zero_border_and_margin_for_inner_workspace_targets(self) -> None:
        space_bar = _declarations_for(self.css, "#panel .panel-button.space-bar")
        workspace_box = _declarations_for(self.css, "#panel .panel-button.space-bar .workspace-box")
        self.assertEqual(space_bar.get("border"), "none")
        self.assertEqual(_top_spacing_px(space_bar.get("margin", "0")), 0.0)
        self.assertEqual(_top_spacing_px(workspace_box.get("margin", "0")), 0.0)
        self.assertEqual(_top_spacing_px(workspace_box.get("padding", "0")), 0.0)


if __name__ == "__main__":
    unittest.main()
