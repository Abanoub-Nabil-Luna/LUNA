"""LUNA LABS unified launcher (standard library only).

Launch targets:
  control-tower  Control Tower GUI (default)
  cli            Control Tower command-line interface
  desktop        LUNA Desktop (requires PySide6 and the desktop requirements)
"""
from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESKTOP_DIR = ROOT / "products" / "luna-desktop"


def _bootstrap(*paths: Path) -> None:
    for path in paths:
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def _run_entry(entry: Path, extra: list) -> None:
    sys.argv = [str(entry), *extra]
    runpy.run_path(str(entry), run_name="__main__")


def launch_control_tower(extra: list) -> None:
    _bootstrap(ROOT)
    _run_entry(ROOT / "control_tower_app.py", extra)


def launch_cli(extra: list) -> None:
    _bootstrap(ROOT)
    _run_entry(ROOT / "control_tower_cli.py", extra)


def launch_desktop(extra: list) -> None:
    entry = DESKTOP_DIR / "luna_app.py"
    if not entry.is_file():
        raise SystemExit("LUNA Desktop is not available at products/luna-desktop/luna_app.py.")
    _bootstrap(DESKTOP_DIR)
    _run_entry(entry, extra)


LAUNCHERS = {
    "control-tower": launch_control_tower,
    "cli": launch_cli,
    "desktop": launch_desktop,
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="luna",
        description="LUNA LABS unified launcher",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="control-tower",
        choices=sorted(LAUNCHERS),
        help="what to launch (default: control-tower)",
    )
    args, extra = parser.parse_known_args(argv)
    LAUNCHERS[args.target](extra)
    return 0


if __name__ == "__main__":
    sys.exit(main())
