"""Browser adapter contract. Real drivers (Chromium via CDP/Playwright, Firefox via WebDriver BiDi)
are NOT implemented here (no network to install/verify them); this defines what they must do."""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional

SENSITIVE_INPUT_TYPES = {"password"}


class SensitiveFieldRefusal(Exception):
    """Automation must never type into password fields."""


class HumanRequired(Exception):
    """CAPTCHA / login wall: stop and hand control back to the user."""


@dataclass
class Tab:
    id: str
    url: str
    title: str


@dataclass
class Element:
    ref: str
    role: str
    name: str
    input_type: str = ""


class BrowserAdapter(ABC):
    family: str = "unknown"          # chromium | firefox
    protocol: str = ""               # cdp | webdriver-bidi
    @abstractmethod
    def available(self) -> bool: ...
    @abstractmethod
    def tabs(self) -> List[Tab]: ...
    @abstractmethod
    def navigate(self, url: str) -> Tab: ...
    @abstractmethod
    def read_page(self) -> str: ...
    @abstractmethod
    def elements(self) -> List[Element]: ...
    @abstractmethod
    def click(self, ref: str) -> None: ...
    @abstractmethod
    def _type(self, ref: str, value: str) -> None: ...

    def fill(self, ref: str, value: str) -> None:
        el = next((e for e in self.elements() if e.ref == ref), None)
        if el is None:
            raise KeyError(ref)
        if el.input_type in SENSITIVE_INPUT_TYPES:
            raise SensitiveFieldRefusal(f"refusing to type into {el.input_type} field {el.name!r}")
        self._type(ref, value)

    def check_human_required(self) -> None:
        text = self.read_page().lower()
        if any(k in text for k in ("captcha", "verify you are human", "i'm not a robot")):
            raise HumanRequired("CAPTCHA detected")


class BrowserRegistry:
    def __init__(self) -> None:
        self._adapters: Dict[str, BrowserAdapter] = {}

    def register(self, name: str, adapter: BrowserAdapter) -> None:
        self._adapters[name] = adapter

    def available(self) -> List[str]:
        return [n for n, a in self._adapters.items() if a.available()]

    def get(self, name: Optional[str] = None) -> BrowserAdapter:
        names = self.available()
        if name:
            if name not in names:
                raise LookupError(f"browser {name!r} not available (have: {names})")
            return self._adapters[name]
        if not names:
            raise LookupError("no browser adapter available")
        return self._adapters[names[0]]


class FakeBrowserAdapter(BrowserAdapter):
    """In-memory adapter for tests and for developing the UI contract without a real browser."""
    def __init__(self, family: str = "chromium", protocol: str = "cdp", up: bool = True):
        self.family, self.protocol, self._up = family, protocol, up
        self._tab = Tab("1", "about:blank", "")
        self.pages: Dict[str, str] = {}
        self._els: List[Element] = []
        self.typed: Dict[str, str] = {}
        self.clicked: List[str] = []

    def available(self) -> bool: return self._up
    def tabs(self) -> List[Tab]: return [self._tab]
    def navigate(self, url: str) -> Tab:
        self._tab = Tab("1", url, url)
        return self._tab
    def read_page(self) -> str: return self.pages.get(self._tab.url, "")
    def elements(self) -> List[Element]: return list(self._els)
    def click(self, ref: str) -> None: self.clicked.append(ref)
    def _type(self, ref: str, value: str) -> None: self.typed[ref] = value
