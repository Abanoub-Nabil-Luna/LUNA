"""Optional Selenium automation using the browser already installed on Windows."""
from __future__ import annotations

import threading

from .browser import validate_url, BrowserIntegrationError


class SeleniumBrowser:
    """Keeps one visible, isolated WebDriver session for an explicit user task."""

    _driver = None
    _lock = threading.RLock()

    @classmethod
    def available(cls) -> bool:
        try:
            import selenium  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def navigate(cls, url: str, browser: str = "chrome") -> str:
        safe_url = validate_url(url)
        with cls._lock:
            if cls._driver is None:
                try:
                    from selenium import webdriver
                    from selenium.webdriver.chrome.options import Options as ChromeOptions
                    from selenium.webdriver.edge.options import Options as EdgeOptions
                except ImportError as exc:
                    raise BrowserIntegrationError(
                        "Install the optional Selenium adapter from requirements-browser.txt."
                    ) from exc

                choice = (browser or "chrome").strip().lower()
                if choice == "chrome":
                    options = ChromeOptions()
                    options.add_argument("--new-window")
                    options.add_argument("--disable-background-networking")
                    cls._driver = webdriver.Chrome(options=options)
                elif choice == "edge":
                    options = EdgeOptions()
                    options.add_argument("--new-window")
                    cls._driver = webdriver.Edge(options=options)
                else:
                    raise ValueError("Browser must be chrome or edge.")
            cls._driver.get(safe_url)
            return cls._driver.title or "Browser page opened."

    @classmethod
    def read_page(cls, max_chars: int = 12000) -> str:
        if not 100 <= max_chars <= 30000:
            raise ValueError("max_chars must be between 100 and 30000.")
        with cls._lock:
            if cls._driver is None:
                raise BrowserIntegrationError("No LUNA-controlled browser session is open.")
            title = cls._driver.title or ""
            url = cls._driver.current_url or ""
            body = cls._driver.find_element("tag name", "body").text
            return ("Title: " + title + "\nURL: " + url + "\n\n" + body)[:max_chars]

    @classmethod
    def close(cls) -> bool:
        with cls._lock:
            if cls._driver is None:
                return False
            try:
                cls._driver.quit()
            finally:
                cls._driver = None
            return True
