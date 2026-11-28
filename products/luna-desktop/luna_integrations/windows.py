"""Conservative Windows desktop inspection and focus helpers."""
import logging
import os
import platform
from dataclasses import dataclass


logger = logging.getLogger(__name__)


class IntegrationUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class WindowInfo:
    title: str
    process_id: int | None = None
    handle: int | None = None


class WindowsController:
    """Read-only window enumeration plus explicit, non-destructive focus."""

    @staticmethod
    def _require_windows():
        if os.name != "nt":
            raise IntegrationUnavailable("Windows UI automation is available only on Windows.")

    @staticmethod
    def list_windows() -> list[WindowInfo]:
        WindowsController._require_windows()
        try:
            from pywinauto import Desktop
        except ImportError as exc:
            raise IntegrationUnavailable(
                "Install the optional Windows integration: pip install -r requirements-windows.txt"
            ) from exc
        result = []
        for window in Desktop(backend="uia").windows():
            try:
                title = window.window_text().strip()
                if title:
                    result.append(WindowInfo(
                        title=title,
                        process_id=window.process_id(),
                        handle=window.handle,
                    ))
            except Exception as exc:
                logger.debug("Skipped an inaccessible window entry (%s).", type(exc).__name__)
                continue
        return result

    @staticmethod
    def focus_window(title_contains: str) -> bool:
        """Focus one uniquely matching visible window; never types or clicks."""
        WindowsController._require_windows()
        query = (title_contains or "").strip().casefold()
        if not query:
            raise ValueError("A non-empty window title fragment is required.")
        try:
            from pywinauto import Desktop
        except ImportError as exc:
            raise IntegrationUnavailable(
                "Install the optional Windows integration: pip install -r requirements-windows.txt"
            ) from exc
        matches = []
        for window in Desktop(backend="uia").windows():
            try:
                if query in window.window_text().casefold() and window.is_visible():
                    matches.append(window)
            except Exception as exc:
                logger.debug("Skipped a window during focus matching (%s).", type(exc).__name__)
                continue
        if len(matches) != 1:
            if not matches:
                return False
            raise ValueError("More than one window matches; use a more specific title.")
        matches[0].set_focus()
        return True
