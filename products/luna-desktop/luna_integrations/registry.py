"""A small, auditable registry of built-in LUNA integrations."""
from dataclasses import dataclass


@dataclass(frozen=True)
class IntegrationStatus:
    name: str
    available: bool
    detail: str


def integration_status() -> list[IntegrationStatus]:
    import importlib.util
    checks = [
        ("Windows UI automation", "pywinauto", "Optional: requirements-windows.txt"),
        ("Browser automation (Windows 10/11)", "selenium", "Optional: requirements-browser.txt; uses installed Chrome/Edge; driver may download on first run"),
        ("Browser automation (Playwright)", "playwright", "Optional alternative; official Python docs currently list Windows 11+"),
        ("Screen capture", "mss", "Optional: requirements-screen.txt"),
        ("OCR", "rapidocr", "Optional maintained RapidOCR CPU backend with Arabic RTL support: requirements-ocr.txt"),
        ("PDF reader", "pypdf", "Optional: requirements-documents.txt"),
        ("Word reader", "docx", "Optional: requirements-documents.txt"),
        ("Excel reader", "openpyxl", "Optional: requirements-documents.txt"),
        ("PowerPoint reader", "pptx", "Optional: requirements-documents.txt"),
        ("Wake word", "openwakeword", "Optional engine only; Arabic model is not bundled"),
        ("Speech recognition (Faster-Whisper)", "faster_whisper", "Optional high-quality CPU/int8: requirements-stt.txt"),
        ("Speech recognition (Vosk)", "vosk", "Optional lower-memory alternative: requirements-stt-lite.txt"),
        ("MCP SDK", "mcp", "Optional official SDK: requirements-mcp.txt (Python 3.11+); every server/tool call requires approval"),
        ("Encrypted database (SQLCipher)", "sqlcipher3", "Optional: requirements-encryption.txt; not enabled for existing user data until key recovery and migration are approved"),
        ("Windows Credential Manager key store", "keyring", "Direct WinVaultKeyring adapter; refuses file-backed or failing backends and requires key read-back verification"),
    ]
    return [
        IntegrationStatus(name, importlib.util.find_spec(module) is not None, detail)
        for name, module, detail in checks
    ]
