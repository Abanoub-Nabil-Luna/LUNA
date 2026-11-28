"""Unified LUNA browser session facade with explicit automation selection."""
from __future__ import annotations

import threading
import webbrowser

from .browser import BrowserController, validate_url, BrowserIntegrationError
from .selenium_browser import SeleniumBrowser


class BrowserEngine:
    """Use Selenium for managed read/automation; default browser for simple opening.

    It never attaches to a personal browser profile or starts automation implicitly.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self._mode = None

    def open(self, url: str, automation: bool = False, browser: str = "chrome") -> str:
        safe_url = validate_url(url)
        with self._lock:
            if automation:
                title = SeleniumBrowser.navigate(safe_url, browser=browser)
                self._mode = "selenium"
                return title
            opened = BrowserController.open_url(safe_url)
            if not opened:
                raise BrowserIntegrationError("The default browser could not be opened.")
            self._mode = "default"
            return "Opened in the default browser."

    def read_page(self, max_chars: int = 12000) -> str:
        with self._lock:
            if self._mode != "selenium":
                raise BrowserIntegrationError("Page reading requires an explicitly opened LUNA automation session.")
            return SeleniumBrowser.read_page(max_chars=max_chars)

    def close(self) -> bool:
        with self._lock:
            closed = SeleniumBrowser.close() if self._mode == "selenium" else False
            self._mode = None
            return closed
