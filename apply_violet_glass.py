"""Apply the LUNA Violet Glass identity to luna_app.py and tests/test_luna.py.

Run once from products/luna-desktop after copying the new luna_ui files:

    python apply_violet_glass.py

Every edit is checked against an exact anchor. If any anchor is missing or
matches a different number of times than expected, nothing is written. Backups
are saved next to each file as *.pre-violet.bak.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "luna_app.py"
TESTS = ROOT / "tests" / "test_luna.py"


class PatchError(RuntimeError):
    pass


def literal(text: str, old: str, new: str, label: str, count: int = 1) -> str:
    found = text.count(old)
    if found != count:
        raise PatchError("{}: expected {} match(es), found {}".format(label, count, found))
    return text.replace(old, new)


def regex(text: str, pattern: str, new: str, label: str, count: int = 1) -> str:
    result, found = re.subn(pattern, lambda _m: new, text, flags=re.DOTALL)
    if found != count:
        raise PatchError("{}: expected {} match(es), found {}".format(label, count, found))
    return result


def patch_app(text: str) -> str:
    # 1. imports -------------------------------------------------------
    text = literal(
        text,
        "from luna_ui.theme import FROST_TOKENS\n"
        "from luna_ui.theme.stylesheet import build_stylesheet\n",
        "from luna_ui.theme import (\n"
        "    VIOLET_TOKENS as TOKENS, THEME_NAME, VIOLET_THEME, state_from_status,\n"
        ")\n"
        "from luna_ui.theme.stylesheet import build_stylesheet\n"
        "from luna_ui.theme.motion import (\n"
        "    stagger_reveal, install_tab_crossfade, install_dialog_fade,\n"
        ")\n"
        "from luna_ui.backdrop import paint_backdrop\n"
        "from luna_ui.orb import LunaOrb\n",
        "imports",
    )

    # 2. old themes + old design tokens -> one theme ---------------------
    text = regex(
        text,
        r"THEMES = \{\n.*?\n\}\n\nDESIGN_TOKENS = \{\n.*?\n\}\n",
        "THEMES = {THEME_NAME: dict(VIOLET_THEME)}\n",
        "themes block",
    )
    text = literal(text, '"LUNA Frost"', "THEME_NAME", "theme name", count=2)

    # 3. chat bubbles on a dark surface -----------------------------------
    text = literal(
        text, 'bubble = color_with_alpha(theme["card"], 205)',
        'bubble = TOKENS["color"]["bubble_system"]', "system bubble",
    )
    text = literal(
        text, 'bubble = color_with_alpha(theme["card"], 246)',
        'bubble = TOKENS["color"]["bubble_assistant"]', "assistant bubble",
    )
    text = literal(
        text,
        "        self.chat_view.setOpenExternalLinks(True)\n",
        "        self.chat_view.setOpenExternalLinks(True)\n"
        "        self.chat_view.document().setDefaultStyleSheet(\n"
        '            "a {{ color: {link}; }} code {{ background-color: {code}; }} "\n'
        '            "pre {{ background-color: {code}; }}".format(\n'
        '                link=TOKENS["color"]["text_link"], code=TOKENS["color"]["code_bg"],\n'
        "            )\n"
        "        )\n",
        "chat link style",
    )

    # 4. orb: remove the old class (new one lives in luna_ui/orb.py) -------
    text = regex(
        text,
        r"class LunaOrb\(QWidget\):\n.*?\n\n\nclass HomePage\(QWidget\):",
        "class HomePage(QWidget):",
        "old orb class",
    )

    # 5. home page: keep a handle on the orb, reveal once ------------------
    text = literal(
        text,
        "        orb_row.addWidget(LunaOrb(), 0, Qt.AlignmentFlag.AlignCenter)\n",
        "        self.orb = LunaOrb()\n"
        "        orb_row.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignCenter)\n",
        "orb handle",
    )
    text = literal(
        text,
        "        layout.addLayout(cards)\n"
        "        layout.addStretch(1)\n"
        "\n"
        "    def start_chat(self):\n",
        "        layout.addLayout(cards)\n"
        "        layout.addStretch(1)\n"
        "        self._reveal_targets = [\n"
        "            title, subtitle, self.orb, cta, voice_card, memory_card, privacy_card,\n"
        "        ]\n"
        "        self._revealed = False\n"
        "\n"
        "    def showEvent(self, event):\n"
        "        super().showEvent(event)\n"
        "        if not self._revealed:\n"
        "            self._revealed = True\n"
        "            stagger_reveal(self._reveal_targets)\n"
        "\n"
        "    def start_chat(self):\n",
        "home reveal",
    )

    # 6. LoreCanvas colours ------------------------------------------------
    for old, new, count, label in (
        ('QColor("#edf6ff")', 'QColor(TOKENS["color"]["surface_deep"])', 1, "lore bg"),
        ('QColor("#87aeda")', 'QColor(TOKENS["color"]["accent"])', 1, "lore hub"),
        ('QColor("#17304f")', 'QColor(TOKENS["color"]["text_primary"])', 2, "lore text"),
        ('QColor("#61758c")', 'QColor(TOKENS["color"]["text_secondary"])', 1, "lore empty"),
        ('QColor("#75a8df")', 'QColor(TOKENS["color"]["accent"])', 1, "lore edge"),
        ('painter.setBrush(QColor("#ffffff"))',
         'painter.setBrush(QColor(TOKENS["color"]["node_fill"]))', 1, "lore node"),
    ):
        text = literal(text, old, new, label, count=count)

    # 7. status: orb state + stable header border ---------------------------
    text = literal(
        text,
        '        self.island.setText("LUNA  •  " + text)\n',
        '        self.island.setText("LUNA  •  " + text)\n'
        "        home = self.tabs.widget(0)\n"
        '        orb = getattr(home, "orb", None)\n'
        "        if orb is not None:\n"
        "            orb.set_state(state_from_status(text))\n",
        "status orb",
    )
    text = literal(text, "border: 2px solid {}; border-radius: 16px;",
                   "border: 1px solid {}; border-radius: 16px;", "header border")
    text = literal(
        text, '        self.color = QColor("#7098ff")\n',
        '        self.color = QColor(TOKENS["color"]["accent"])\n', "edge glow",
    )

    # 8. window backdrop (cached) --------------------------------------------
    text = regex(
        text,
        r"    def paintEvent\(self, event\):\n"
        r'        theme = THEMES\[self\.config\["theme"\]\]\n'
        r".*?        super\(\)\.paintEvent\(event\)\n",
        "    def paintEvent(self, event):\n"
        "        painter = QPainter(self)\n"
        "        paint_backdrop(painter, self.size())\n"
        "        painter.end()\n"
        "        super().paintEvent(event)\n",
        "window paintEvent",
    )

    # 9. page crossfade + settings dialog fade --------------------------------
    text = literal(
        text,
        "        self.apply_theme()\n"
        "        self.apply_config_to_controls()\n"
        "        self.timer = QTimer(self)\n",
        "        self.apply_theme()\n"
        "        self.apply_config_to_controls()\n"
        "        install_tab_crossfade(self.tabs)\n"
        "        self.timer = QTimer(self)\n",
        "tab crossfade",
    )
    text = literal(
        text,
        "        buttons.rejected.connect(self.reject)\n"
        "        layout.addWidget(buttons)\n"
        "\n"
        "    def test_mcp_connection(self):\n",
        "        buttons.rejected.connect(self.reject)\n"
        "        layout.addWidget(buttons)\n"
        "        install_dialog_fade(self)\n"
        "\n"
        "    def test_mcp_connection(self):\n",
        "settings dialog fade",
    )

    # 10. last: token alias --------------------------------------------------
    text = text.replace("FROST_TOKENS", "TOKENS")
    leftovers = [n for n, line in enumerate(text.splitlines(), 1)
                 if re.search(r"frost", line, re.IGNORECASE)]
    if leftovers:
        raise PatchError("old Frost references remain in luna_app.py at lines {}".format(leftovers))
    return text


def patch_tests(text: str) -> str:
    text = literal(text, 'luna_app.THEMES["LUNA Frost"]',
                   "luna_app.THEMES[luna_app.THEME_NAME]", "tests: stylesheet theme")
    text = literal(text, 'self.assertEqual(config["theme"], "LUNA Frost")',
                   'self.assertEqual(config["theme"], luna_app.THEME_NAME)', "tests: default theme")
    text = literal(text, "self.assertEqual(len(luna_app.THEMES), 6)",
                   "self.assertEqual(len(luna_app.THEMES), 1)", "tests: theme count")
    text = literal(text, "test_shared_frost_stylesheet_contains_shell_and_chat_surfaces",
                   "test_shared_violet_stylesheet_contains_shell_and_chat_surfaces", "tests: rename 1")
    text = literal(
        text,
        "    def test_frost_shell_pages_are_real_widgets(self):\n",
        "    def test_legacy_theme_names_migrate_to_violet_glass(self):\n"
        '        for legacy in ("LUNA Frost", "Neon Cyan", "Light Clean"):\n'
        "            luna_app.CONFIG_FILE.write_text(\n"
        '                luna_app.json.dumps({"theme": legacy}), encoding="utf-8")\n'
        '            self.assertEqual(luna_app.load_config()["theme"], luna_app.THEME_NAME)\n'
        "\n"
        "    def test_violet_shell_pages_are_real_widgets(self):\n",
        "tests: migration + rename 2",
    )
    leftovers = [n for n, line in enumerate(text.splitlines(), 1)
                 if re.search(r"frost", line, re.IGNORECASE)]
    if leftovers:
        raise PatchError("old Frost references remain in test_luna.py at lines {}".format(leftovers))
    return text


def report_remaining() -> None:
    skip = {".git", ".venv", "node_modules", "__pycache__"}
    hits = []
    for path in ROOT.parents[1].rglob("*"):
        if not path.is_file() or any(part in skip for part in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".md", ".txt", ".csv", ".yml", ".yaml", ".json", ".bat"}:
            continue
        if path.name.endswith(".bak") or path.name == "apply_violet_glass.py":
            continue
        try:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"frost", line, re.IGNORECASE):
                    hits.append("{}:{}".format(path.relative_to(ROOT.parents[1]), number))
        except (OSError, UnicodeError):
            continue
    if hits:
        print("\nRemaining 'Frost' mentions (docs/history; review by hand):")
        for item in hits[:60]:
            print("  " + item)
        if len(hits) > 60:
            print("  ... and {} more".format(len(hits) - 60))
    else:
        print("\nNo 'Frost' mentions left in the repository.")


def main() -> int:
    for path in (APP, TESTS):
        if not path.is_file():
            print("Missing {}. Run this from products/luna-desktop.".format(path))
            return 2
    try:
        new_app = patch_app(APP.read_text(encoding="utf-8"))
        new_tests = patch_tests(TESTS.read_text(encoding="utf-8"))
    except PatchError as exc:
        print("NOT APPLIED (no file was changed): {}".format(exc))
        return 1
    for path, content in ((APP, new_app), (TESTS, new_tests)):
        backup = path.with_name(path.name + ".pre-violet.bak")
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
        path.write_text(content, encoding="utf-8")
        print("patched {} (backup: {})".format(path.name, backup.name))
    report_remaining()
    return 0


if __name__ == "__main__":
    sys.exit(main())
