"""Safe browser opening and opt-in Chromium automation adapter."""
from __future__ import annotations
import logging
import os
import webbrowser
from urllib.parse import urlparse


logger = logging.getLogger(__name__)


class BrowserIntegrationError(RuntimeError):
    pass


def validate_url(url: str) -> str:
    value = (url or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only complete http:// or https:// URLs are allowed.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not allowed.")
    return value


class BrowserController:
    """Open links with the user's default browser.

    Playwright is an explicit optional adapter. Its current official Python
    system requirements list Windows 11+, so Windows 10 use is unsupported.
    """

    @staticmethod
    def open_url(url: str) -> bool:
        return bool(webbrowser.open(validate_url(url), new=2))

    @staticmethod
    def playwright_available() -> bool:
        try:
            import playwright.sync_api  # noqa: F401
            return True
        except ImportError:
            return False

    @staticmethod
    def connect_chromium_cdp(endpoint: str):
        if os.name == "nt":
            version = getattr(__import__("sys"), "getwindowsversion", lambda: None)()
            if version is not None and version.major < 10:
                raise BrowserIntegrationError("Unsupported Windows version.")
        parsed = urlparse(endpoint)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("A local Chromium CDP endpoint such as http://127.0.0.1:9222 is required.")
        host = (parsed.hostname or "").lower()
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("CDP connections are restricted to localhost.")
        if os.name == "nt":
            version = __import__("sys").getwindowsversion()
            if version.major == 10 and version.build < 22000:
                raise BrowserIntegrationError(
                    "Playwright's current official Python requirements list Windows 11+. "
                    "Use the default-browser opener on Windows 10; CDP automation is unsupported there."
                )
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserIntegrationError(
                "Install the optional browser package with requirements-browser.txt."
            ) from exc
        manager = sync_playwright().start()
        try:
            browser = manager.chromium.connect_over_cdp(endpoint)
        except Exception as exc:
            try:
                manager.stop()
            except Exception as cleanup_error:
                logger.warning(
                    "Chromium manager cleanup failed (%s).", type(cleanup_error).__name__
                )
            logger.warning("Chromium CDP connection failed (%s).", type(exc).__name__)
            raise
        return manager, browser
