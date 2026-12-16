import asyncio
import base64
from contextlib import contextmanager
import html
import io
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import requests
from luna_ui.theme import FROST_TOKENS
from luna_ui.theme.stylesheet import build_stylesheet
from luna_integrations.browser import BrowserController
from luna_integrations.documents import DocumentReader
from luna_integrations.ocr import OCRReader
from luna_integrations.windows import WindowsController, IntegrationUnavailable
from luna_integrations.selenium_browser import SeleniumBrowser
from luna_integrations.permissions import PermissionManager, PermissionRequired, builtin_tool_level
from luna_integrations.mcp_client import MCPConnector, MCPServerConfig
from luna_integrations.registry import integration_status
from luna_integrations.capture import capture_png
from luna_integrations.knowledge import KnowledgeBase
from luna_integrations.policy_bridge import SessionPolicy
from luna_integrations.proactive import ProactiveCoordinator
from luna_integrations.browser_engine import BrowserEngine
from luna_integrations.voice_engine import VoiceEngine
from luna_integrations.resource_manager import ResourceManager
from luna_integrations.mcp_agent import MCPAgentBridge
from luna_integrations.skills import SkillRegistry, SkillRegistryError
from luna_integrations.extensions_dialog import ExtensionsDialog
from luna_agents.runtime import LunaAgentRuntime
from luna_agents.orchestrator import Orchestrator, format_council
from luna_agents.agents_center_widget import AgentsCenterWidget
from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRect, QEvent, QSize, QPoint
from PySide6.QtGui import (
    QColor, QGuiApplication, QPixmap, QPainter, QPen, QCursor,
    QLinearGradient, QRadialGradient, QFont, QPainterPath,
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, QLineEdit,
    QPushButton, QLabel, QMessageBox, QDialog, QComboBox, QCheckBox,
    QListWidget, QListWidgetItem, QDialogButtonBox, QTextBrowser, QTabWidget,
    QFormLayout, QInputDialog, QRubberBand, QFrame, QFileDialog,
    QScrollArea, QGraphicsDropShadowEffect,
)

try:
    import keyboard
except ImportError:
    keyboard = None

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    import numpy as np
    import sounddevice as sd
except ImportError:
    np = None
    sd = None

try:
    import edge_tts
    import pygame
except ImportError:
    edge_tts = None
    pygame = None

try:
    from ddgs import DDGS
except ImportError:
    DDGS = None

try:
    import keyring
except ImportError:
    keyring = None

try:
    import mss
    from PIL import Image
except ImportError:
    mss = None
    Image = None

APP_NAME = "LUNA"
CONFIG_DIR = Path.home() / ".luna_ai"
KNOWLEDGE_FILE = CONFIG_DIR / "luna_knowledge.db"
CONFIG_FILE = CONFIG_DIR / "config.json"
DB_FILE = CONFIG_DIR / "luna_memory.db"
TEST_MODE = "--test" in sys.argv
CONFIG_LOAD_WARNING = ""

BUILTIN_SKILLS_DIR = Path(__file__).resolve().parent / "skills"
_SKILL_REGISTRY = None
_SKILL_REGISTRY_SIGNATURE = None


def skill_registry():
    """Lazy, bounded local skills registry; skill scripts are never executed."""
    global _SKILL_REGISTRY, _SKILL_REGISTRY_SIGNATURE
    signature = (str(BUILTIN_SKILLS_DIR), str(CONFIG_DIR / "skills"))
    if _SKILL_REGISTRY is None or _SKILL_REGISTRY_SIGNATURE != signature:
        _SKILL_REGISTRY = SkillRegistry(builtin_roots=[BUILTIN_SKILLS_DIR], user_roots=[CONFIG_DIR / "skills"])
        _SKILL_REGISTRY_SIGNATURE = signature
    return _SKILL_REGISTRY
DEFAULT_WAKE_HOTKEY = "ctrl+alt+l"


def normalize_wake_hotkey(value):
    if not isinstance(value, str):
        return ""
    return "+".join(part.strip().lower() for part in value.split("+") if part.strip())


def is_safe_wake_hotkey(value):
    hotkey = normalize_wake_hotkey(value)
    parts = hotkey.split("+")
    modifiers = {"ctrl", "alt", "shift", "windows", "win"}
    reserved = {
        "ctrl+n", "ctrl+t", "ctrl+w", "ctrl+o", "ctrl+s", "ctrl+p",
        "ctrl+shift+p", "alt+shift+s", "ctrl+alt+h",
        "alt+f4", "ctrl+alt+delete", "ctrl+alt+del", "win+l",
    }
    if hotkey in reserved or len(parts) < 3:
        return False
    if len(set(parts)) != len(parts) or not set(parts[:-1]).issubset(modifiers):
        return False
    key = parts[-1]
    return bool(re.fullmatch(r"[a-z0-9]|f(?:[1-9]|1[0-2])", key))
_BROWSER_ENGINE = BrowserEngine()
_RESOURCE_MANAGER = ResourceManager()


def _shared_ocr_reader():
    return _RESOURCE_MANAGER.get("ocr", OCRReader)


def _shared_voice_engine(vosk_model, whisper_model, language):
    key = "voice:{}:{}:{}".format(vosk_model or "", whisper_model or "", language)
    return _RESOURCE_MANAGER.get(
        key, lambda: VoiceEngine(vosk_model=vosk_model, whisper_model=whisper_model, language=language)
    )
PASSWORD_PATTERNS = (
    r"\bpassword\b", r"\bpasswd\b", r"\bpasscode\b", r"\bpwd\s*=",
    r"كلمة\s*(?:المرور|السر)", r"رمز\s*المرور",
)

THEMES = {
    "LUNA Frost": {"bg": "#eaf4ff", "card": "#d8e9fb", "text": "#17304f", "accent": "#438fe8", "border": "#bed3ea", "input": "#eff7ff"},
    "Neon Cyan": {"bg": "#07131c", "card": "#102431", "text": "#e0f7ff", "accent": "#27d4ef", "border": "#14677a", "input": "#0a1c27"},
    "Midnight Purple": {"bg": "#100d1c", "card": "#201a35", "text": "#f0eaff", "accent": "#ae87ff", "border": "#543b83", "input": "#19142a"},
    "Warm Gold": {"bg": "#17130f", "card": "#2b241a", "text": "#fff3d4", "accent": "#eab65a", "border": "#715323", "input": "#211c16"},
    "Emerald Green": {"bg": "#081710", "card": "#12271b", "text": "#e5fff0", "accent": "#48d694", "border": "#246b49", "input": "#0d2017"},
    "Light Clean": {"bg": "#f4f6fa", "card": "#ffffff", "text": "#172033", "accent": "#3568db", "border": "#d7dce7", "input": "#edf0f6"},
}

DESIGN_TOKENS = {
    "spacing": {"xs": 4, "sm": 8, "md": 16, "lg": 24, "xl": 32},
    "radius": {"sm": 8, "md": 14, "lg": 20, "xl": 28},
    "shadow": {"card": 120, "float": 180, "dialog": 220},
    "motion": {"hover": 120, "panel": 220, "modal": 260},
    "icon": {"sm": 16, "md": 20, "lg": 24},
    "glass": {"surface": 224, "panel": 208, "floating": 238, "dialog": 244},
}
PROVIDERS = {
    "Gemini": ("gemini", "gemini-2.5-flash"),
    "OpenAI": ("openai", "gpt-4o-mini"),
    "Groq": ("groq", "llama-3.3-70b-versatile"),
    "OpenRouter": ("openrouter", "openai/gpt-4o-mini"),
    "DeepSeek": ("deepseek", "deepseek-flash"),
    "Mistral": ("mistral", "mistral-small-latest"),
    "Qwen": ("qwen", "qwen4-max"),
    "NVIDIA NIM": ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b"),
}
OPENAI_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "mistral": "https://api.mistral.ai/openai/v1/chat/completions",
    "qwen": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
}


def load_config():
    defaults = {
        "provider": "Gemini", "model": "gemini-2.5-flash", "theme": "LUNA Frost", "active_skill": "",
        "persona": "ودود", "proactive_interval": 60, "proactive_enabled": False,
        "gaming_mode": False, "incognito": False, "focus_mode": False,
        "wake_word_enabled": False, "voice_enabled": True, "web_search_enabled": False,
        "voice_language": "ar-SA", "wake_hotkey": DEFAULT_WAKE_HOTKEY,
        "stt_engine": "vosk",
        "stt_model_path": str(CONFIG_DIR / "models" / "vosk-ar"),
        "cloud_speech_consent": False,
        "cloud_tts_consent": False,
        "mcp_server_enabled": False,
        "mcp_server_name": "",
        "mcp_server_command": "",
        "mcp_server_args": "[]",
    }
    global CONFIG_LOAD_WARNING
    CONFIG_LOAD_WARNING = ""
    legacy_key = None
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("ملف الإعدادات لا يحتوي كائن JSON.")
        except (OSError, ValueError):
            corrupt_file = CONFIG_FILE.with_name(CONFIG_FILE.name + ".corrupt")
            suffix = 1
            while corrupt_file.exists():
                corrupt_file = CONFIG_FILE.with_name(
                    CONFIG_FILE.name + ".corrupt.{}".format(suffix)
                )
                suffix += 1
            try:
                CONFIG_FILE.replace(corrupt_file)
                CONFIG_LOAD_WARNING = (
                    "ملف الإعدادات تالف؛ تم نقله إلى {} وبدأت لونا بالإعدادات الافتراضية."
                    .format(corrupt_file.name)
                )
            except OSError:
                CONFIG_LOAD_WARNING = (
                    "تعذر قراءة ملف الإعدادات التالف. بدأت لونا بالإعدادات الافتراضية، "
                    "لكن الملف الأصلي لم يمكن نقله."
                )
            data = {}
        legacy_key = data.pop("api_key", None) or data.pop("legacy_api_key", None)
        provider_names = {provider.lower(): name for name, (provider, _) in PROVIDERS.items()}
        configured_provider = data.get("provider")
        if isinstance(configured_provider, str) and configured_provider.lower() in provider_names:
            data["provider"] = provider_names[configured_provider.lower()]
        defaults.update(data)
    if defaults["provider"] not in PROVIDERS:
        defaults["provider"] = "Gemini"
    if defaults["theme"] not in THEMES:
        defaults["theme"] = "LUNA Frost"
    if not is_safe_wake_hotkey(defaults.get("wake_hotkey")):
        defaults["wake_hotkey"] = DEFAULT_WAKE_HOTKEY
        CONFIG_LOAD_WARNING = (
            CONFIG_LOAD_WARNING
            or "اختصار التنبيه المحفوظ غير صالح أو يتعارض مع اختصارات شائعة؛ "
               "تم استخدام Ctrl+Alt+L."
        )
    if legacy_key:
        if keyring is None:
            raise RuntimeError("عُثر على مفتاح قديم غير مشفر؛ ثبّت keyring لنقله بأمان.")
        keyring.set_password("LUNA", defaults["provider"], legacy_key)
        save_config(defaults)
    return defaults


def save_config(config):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(CONFIG_FILE)


def api_key_for(provider):
    if keyring is None:
        raise RuntimeError("تخزين المفاتيح غير متاح؛ ثبّت keyring.")
    return keyring.get_password("LUNA", provider)


def save_api_key(provider, value):
    if keyring is None:
        raise RuntimeError("تعذر تحميل keyring؛ ثبّت المتطلبات قبل حفظ المفتاح بأمان.")
    if value.strip():
        keyring.set_password("LUNA", provider, value.strip())


def init_db():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with db_connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS memory "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, value TEXT, created TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS chat "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, text TEXT, ts TEXT)"
        )


@contextmanager
def db_connection():
    conn = sqlite3.connect(DB_FILE)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def memory_rows():
    with db_connection() as conn:
        return conn.execute("SELECT id, key, value, created FROM memory ORDER BY id DESC").fetchall()


MAX_MEMORY_CONTEXT_ITEMS = 20
MAX_MEMORY_CONTEXT_CHARS = 6000


def memory_context_rows(query, limit=MAX_MEMORY_CONTEXT_ITEMS, max_chars=MAX_MEMORY_CONTEXT_CHARS):
    """Select relevant/recent memories within a stable prompt-size budget."""
    rows = memory_rows()
    query_terms = set(re.findall(r"[\w\u0600-\u06ff]{2,}", (query or "").lower()))
    ranked = []
    for index, row in enumerate(rows):
        memory_text = (str(row[1]) + " " + str(row[2])).lower()
        memory_terms = set(re.findall(r"[\w\u0600-\u06ff]{2,}", memory_text))
        score = len(query_terms.intersection(memory_terms))
        ranked.append((score, index, row))
    if query_terms and any(score for score, _index, _row in ranked):
        ranked.sort(key=lambda item: (-item[0], item[1]))
    else:
        ranked.sort(key=lambda item: item[1])

    selected = []
    used_chars = 0
    for _score, _index, row in ranked:
        if len(selected) >= max(1, int(limit)):
            break
        key, value = str(row[1]), str(row[2])
        remaining = int(max_chars) - used_chars
        if remaining <= len(key) + 4:
            break
        full = key + ": " + value
        if len(full) > remaining:
            value = value[: max(0, remaining - len(key) - 3)].rstrip() + "…"
            full = key + ": " + value
        selected.append((row[0], key, value, row[3]))
        used_chars += len(full) + 1
        if used_chars >= max_chars:
            break
    return selected


def save_memory(key, value, memory_id=None):
    key, value = key.strip(), value.strip()
    if not key or not value:
        raise ValueError("يجب إدخال عنوان ومحتوى للذكرى.")
    with db_connection() as conn:
        if memory_id is None:
            conn.execute(
                "INSERT INTO memory (key, value, created) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, created=excluded.created",
                (key, value, time.strftime("%Y-%m-%d %H:%M")),
            )
        else:
            conn.execute("UPDATE memory SET key=?, value=? WHERE id=?", (key, value, memory_id))


def delete_memory(memory_id):
    with db_connection() as conn:
        conn.execute("DELETE FROM memory WHERE id=?", (memory_id,))


def store_chat(role, text):
    with db_connection() as conn:
        conn.execute(
            "INSERT INTO chat (role, text, ts) VALUES (?, ?, ?)",
            (role, text, time.strftime("%Y-%m-%d %H:%M:%S")),
        )


def recent_chat(limit=12):
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT role, text FROM chat ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"role": role, "content": text} for role, text in reversed(rows)]


def clear_chat_history():
    with db_connection() as conn:
        conn.execute("DELETE FROM chat")


def chat_count():
    with db_connection() as conn:
        row = conn.execute("SELECT COUNT(*) FROM chat").fetchone()
    return int(row[0] if row else 0)


def capture_screen(region=None):
    if isinstance(region, dict):
        region = (
            int(region.get("left", 0)), int(region.get("top", 0)),
            int(region.get("width", 0)), int(region.get("height", 0)),
        )
    png_data = capture_png(region)
    image = Image.open(io.BytesIO(png_data)).convert("RGB")
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=82)
    return output.getvalue()

def web_search(query, limit=5):
    if DDGS is None:
        raise RuntimeError("البحث الحي غير متاح؛ ثبّت ddgs.")
    results = DDGS(timeout=8).text(query, max_results=limit)
    items = list(results or [])
    if not items:
        return "لم يُعثر على نتائج."
    return "\n".join(
        "{}. {}\n{}\n{}".format(
            i, item.get("title", "نتيجة"),
            item.get("body", ""), item.get("href", ""),
        )
        for i, item in enumerate(items, 1)
    )


def post_json_with_retry(url, *, max_attempts=2, retry_statuses=(502, 503, 504), **kwargs):
    """Retry only explicit transient gateway responses; never replay ambiguous timeouts."""
    attempts = max(1, min(int(max_attempts), 2))
    for attempt in range(attempts):
        response = requests.post(url, **kwargs)
        if response.status_code not in retry_statuses or attempt + 1 >= attempts:
            return response
        time.sleep(0.5 * (attempt + 1))
    raise RuntimeError("تعذر إكمال طلب API بعد محاولات محدودة.")


def best_effort_web_search(query):
    """Return search context when available without failing the main assistant request."""
    try:
        return web_search(query), ""
    except Exception:
        return "", "تعذر البحث الحي؛ سيستمر الرد دون نتائج ويب."


AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open one of the supported Windows apps: notepad, calculator, explorer, paint, browser.",
            "parameters": {"type": "object", "properties": {"app": {"type": "string", "enum": ["notepad", "calculator", "explorer", "paint", "browser"]}}, "required": ["app"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the live web and return results with source URLs.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "organize_downloads",
            "description": "Move files in the user's Downloads folder into type-based folders. Requires explicit user confirmation.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_document",
            "description": "Create a new UTF-8 text file inside the user's Documents folder. Never overwrite an existing file; requires confirmation.",
            "parameters": {"type": "object", "properties": {"filename": {"type": "string"}, "content": {"type": "string"}}, "required": ["filename", "content"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type ordinary, non-sensitive text into the currently focused application. Requires confirmation. Never type credentials or passwords.",
            "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "List visible Windows window titles. Requires explicit confirmation because titles may reveal private information.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Focus one uniquely matching visible Windows window. Requires explicit confirmation.",
            "parameters": {"type": "object", "properties": {"title_contains": {"type": "string"}}, "required": ["title_contains"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_navigate",
            "description": "Open a visible LUNA-controlled Chrome or Edge browser and navigate to an HTTP/HTTPS URL. Requires explicit confirmation.",
            "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "browser": {"type": "string", "enum": ["chrome", "edge"]}}, "required": ["url"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_read_page",
            "description": "Read the visible LUNA-controlled browser page and send up to 12000 characters to the assistant. Requires explicit confirmation.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_close",
            "description": "Close the browser window opened and controlled by LUNA. Requires explicit confirmation.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Save a durable fact, preference, or note for the user in the local knowledge memory. Local-only storage; blocked while incognito mode is active. Requires confirmation.",
            "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": "Search previously saved facts and notes in the local knowledge memory (Arabic-aware, offline).",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        },
    },
]

GEMINI_FUNCTIONS = [
    {
        "name": item["function"]["name"],
        "description": item["function"]["description"],
        "parameters": item["function"]["parameters"],
    }
    for item in AGENT_TOOLS
]


class AIClient:
    def __init__(self, config):
        self.provider = config["provider"]
        self.model = config["model"].strip()
        self.api_key = api_key_for(self.provider)
        if not self.api_key:
            raise RuntimeError("لم يُحفظ مفتاح API لهذا المزود. افتح الإعدادات وأدخله أولًا.")
        if not self.model:
            raise RuntimeError("اسم النموذج فارغ.")

    def chat(self, messages, image=None, use_tools=False, tools=None):
        if self.provider == "Gemini":
            return self._gemini(messages, image, use_tools, tools=tools)
        return self._openai(messages, image, use_tools, tools=tools)

    def _openai(self, messages, image, use_tools, tools=None):
        endpoint = OPENAI_ENDPOINTS[PROVIDERS[self.provider][0]]
        payload_messages = [dict(message) for message in messages]
        if image:
            # Tool results and assistant messages may follow the user's prompt
            # during an agent loop. Keep the image attached to the latest user turn.
            latest_user = next(
                (message for message in reversed(payload_messages) if message.get("role") == "user"),
                None,
            )
            if latest_user is not None:
                image_part = {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")},
                }
                content = latest_user.get("content", "")
                if isinstance(content, list):
                    latest_user["content"] = list(content)
                    if not any(
                        isinstance(part, dict) and part.get("type") == "image_url"
                        for part in latest_user["content"]
                    ):
                        latest_user["content"].append(image_part)
                else:
                    latest_user["content"] = [
                        {"type": "text", "text": content},
                        image_part,
                    ]
        payload = {"model": self.model, "messages": payload_messages, "temperature": 0.6}
        if use_tools:
            payload["tools"] = tools if tools is not None else AGENT_TOOLS
            payload["tool_choice"] = "auto"
        response = post_json_with_retry(
            endpoint,
            headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"},
            json=payload,
            timeout=90,
        )
        if not response.ok:
            raise RuntimeError("خطأ API {}: {}".format(response.status_code, response.text[:800].replace(self.api_key, "[REDACTED]")))
        data = response.json()
        message = data["choices"][0]["message"]
        calls = []
        for call in message.get("tool_calls", []):
            try:
                arguments = json.loads(call["function"]["arguments"])
            except (ValueError, KeyError) as exc:
                raise RuntimeError("أعاد النموذج وسيط أداة غير صالح.") from exc
            calls.append({
                "id": call["id"], "name": call["function"]["name"],
                "arguments": arguments,
            })
        return message.get("content") or "", calls

    def _gemini(self, messages, image, use_tools, tools=None):
        contents = []
        latest_user = next(
            (message for message in reversed(messages) if message.get("role") == "user"),
            None,
        )
        for message in messages:
            role = message["role"]
            if role == "system":
                continue
            if role == "tool":
                try:
                    result = json.loads(message.get("content", "{}"))
                except ValueError:
                    result = {"result": message.get("content", "")}
                contents.append({
                    "role": "user",
                    "parts": [{"functionResponse": {"name": message["name"], "response": result}}],
                })
                continue
            if role == "assistant" and message.get("tool_calls"):
                parts = []
                for call in message["tool_calls"]:
                    function = call["function"]
                    parts.append({
                        "functionCall": {
                            "name": function["name"],
                            "args": json.loads(function["arguments"]),
                        }
                    })
                contents.append({"role": "model", "parts": parts})
                continue
            gemini_role = "model" if role == "assistant" else "user"
            parts = [{"text": message.get("content", "")}]
            if image and message is latest_user:
                parts.append({
                    "inlineData": {
                        "mimeType": "image/jpeg",
                        "data": base64.b64encode(image).decode("ascii"),
                    }
                })
            contents.append({"role": gemini_role, "parts": parts})
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        payload = {"contents": contents, "systemInstruction": {"parts": [{"text": system}]}}
        if use_tools:
            declarations = []
            for item in (tools if tools is not None else AGENT_TOOLS):
                function = item["function"]
                declarations.append({"name": function["name"], "description": function["description"], "parameters": function["parameters"]})
            payload["tools"] = [{"functionDeclarations": declarations}]
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
        ).format(self.model)
        response = post_json_with_retry(
            url, headers={"x-goog-api-key": self.api_key}, json=payload, timeout=90,
        )
        if not response.ok:
            raise RuntimeError("خطأ Gemini API {}: {}".format(response.status_code, response.text[:800]))
        candidate = response.json()["candidates"][0]["content"]["parts"]
        text_parts, calls = [], []
        for part in candidate:
            if "text" in part:
                text_parts.append(part["text"])
            if "functionCall" in part:
                function = part["functionCall"]
                calls.append({
                    "id": function["name"] + "-" + str(len(calls)),
                    "name": function["name"], "arguments": function.get("args", {}),
                })
        return "\n".join(text_parts), calls


class WorkSignals(QObject):
    completed = Signal(str, str)
    failed = Signal(str, str)
    status = Signal(str)
    tool_confirmation = Signal(object)
    wake = Signal(str)


def system_prompt(config, memories, web_context=""):
    personas = {
        "احترافي": "استخدم أسلوبًا مهنيًا واضحًا ومباشرًا.",
        "ودود": "كن ودودًا وطبيعيًا.",
        "مختصر": "أجب بإيجاز مع الحفاظ على الدقة.",
    }
    memory_text = "\n".join("- {}: {}".format(key, value) for _, key, value, _ in memories)
    return (
        "أنت LUNA، مساعد مكتبي. أجب بلغة المستخدم وبمعلومات دقيقة. "
        "لا تطلب أو تكشف كلمات المرور أو بيانات الاعتماد. لا تدّع تنفيذ إجراء لم يحدث. "
        "{}\nالذكريات التي أضافها المستخدم:\n{}\n{}".format(
            personas.get(config.get("persona"), personas["ودود"]),
            memory_text or "لا توجد ذكريات محفوظة.",
            ("نتائج البحث الحي؛ اذكر روابط المصادر عند استخدامها:\n" + web_context) if web_context else "",
        )
    )


def require_safe_text(text):
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in PASSWORD_PATTERNS):
        raise ValueError("تم منع هذا الإجراء لأن النص يبدو أنه يحتوي على بيانات اعتماد أو كلمة مرور.")
    return text


def color_with_alpha(color, alpha):
    value = QColor(color)
    return "rgba({}, {}, {}, {})".format(value.red(), value.green(), value.blue(), alpha)


def open_supported_app(app):
    commands = {
        "notepad": ["notepad.exe"],
        "calculator": ["calc.exe"],
        "paint": ["mspaint.exe"],
    }
    if app == "explorer":
        subprocess.Popen(["explorer.exe", str(Path.home())])
    elif app == "browser":
        BrowserController.open_url("https://www.google.com")
    elif app in commands:
        subprocess.Popen(commands[app])
    else:
        raise ValueError("هذا التطبيق غير مسموح به.")
    return "تم فتح {}.".format(app)


def organize_downloads():
    downloads = Path.home() / "Downloads"
    if not downloads.is_dir():
        raise RuntimeError("مجلد Downloads غير موجود.")
    groups = {
        "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"},
        "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".ppt", ".pptx", ".xls", ".xlsx"},
        "Videos": {".mp4", ".mov", ".mkv", ".avi"},
        "Audio": {".mp3", ".wav", ".m4a", ".flac"},
        "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    }
    moved = 0
    skipped = 0
    for path in downloads.iterdir():
        if not path.is_file():
            continue
        folder = next((name for name, extensions in groups.items() if path.suffix.lower() in extensions), "Other")
        try:
            destination_dir = downloads / folder
            destination_dir.mkdir(exist_ok=True)
            destination = destination_dir / path.name
            if destination.exists():
                stem, suffix, index = path.stem, path.suffix, 1
                while destination.exists():
                    destination = destination_dir / "{} ({}){}".format(stem, index, suffix)
                    index += 1
            path.rename(destination)
            moved += 1
        except OSError:
            # One locked or inaccessible file must not stop the remaining moves.
            skipped += 1
    return "نُظّم {} ملفًا، وتُخُطي {} ملفًا تعذّر نقله.".format(moved, skipped)


def create_document(filename, content):
    require_safe_text(content)
    name = Path(filename).name
    if not name or name in (".", "..") or Path(name).suffix.lower() not in (".txt", ".md"):
        raise ValueError("اسم الملف يجب أن ينتهي بـ .txt أو .md.")
    documents = Path.home() / "Documents"
    documents.mkdir(parents=True, exist_ok=True)
    target = documents / name
    if target.exists():
        raise FileExistsError("الملف موجود بالفعل؛ لن تتم الكتابة فوقه.")
    target.write_text(content, encoding="utf-8")
    return "أُنشئ الملف: {}".format(target)


def type_text(text):
    require_safe_text(text)
    if keyboard is None:
        raise RuntimeError("ميزة الكتابة غير متاحة؛ ثبّت مكتبة keyboard.")
    keyboard.write(text, delay=0.01)
    return "تمت كتابة النص في النافذة النشطة."


def tool_needs_confirmation(name):
    manager = PermissionManager()
    try:
        manager.require(name, builtin_tool_level(name))
    except PermissionRequired:
        return True
    return False

_SESSION_POLICY = None
_SESSION_POLICY_LOCK = threading.Lock()


def session_policy():
    global _SESSION_POLICY
    with _SESSION_POLICY_LOCK:
        if _SESSION_POLICY is None:
            _SESSION_POLICY = SessionPolicy()
        return _SESSION_POLICY


_KNOWLEDGE = None
_KNOWLEDGE_LOCK = threading.Lock()


def knowledge_base():
    global _KNOWLEDGE
    with _KNOWLEDGE_LOCK:
        if _KNOWLEDGE is None:
            _KNOWLEDGE = KnowledgeBase(KNOWLEDGE_FILE, policy=session_policy().raw)
        return _KNOWLEDGE


_PROACTIVE = None
_PROACTIVE_LOCK = threading.Lock()


def proactive_coordinator():
    global _PROACTIVE
    with _PROACTIVE_LOCK:
        if _PROACTIVE is None:
            _PROACTIVE = ProactiveCoordinator(session_policy().raw)
        return _PROACTIVE

_AGENT_ORCHESTRATOR = None
_AGENT_ORCHESTRATOR_LOCK = threading.Lock()
_AGENT_RUNTIME = None
_AGENT_RUNTIME_LOCK = threading.Lock()


def _agent_llm(messages, task_type):
    # Agent roles share LUNA's currently selected provider; tool execution stays
    # in the existing permission-gated desktop agent path.
    answer, calls = AIClient(load_config()).chat(messages, use_tools=False)
    if calls:
        raise RuntimeError("Unexpected tool call in specialist-only model request.")
    return str(answer or "")


def agent_orchestrator():
    global _AGENT_ORCHESTRATOR
    with _AGENT_ORCHESTRATOR_LOCK:
        if _AGENT_ORCHESTRATOR is None:
            _AGENT_ORCHESTRATOR = Orchestrator(_agent_llm, max_workers=2)
        return _AGENT_ORCHESTRATOR


def agent_runtime():
    global _AGENT_RUNTIME
    with _AGENT_RUNTIME_LOCK:
        if _AGENT_RUNTIME is None:
            _AGENT_RUNTIME = LunaAgentRuntime(
                _agent_llm,
                CONFIG_DIR / "lok_data" / "subagent_tasks.json",
                max_workers=2,
            )
        return _AGENT_RUNTIME


def remember_fact(text, kind="fact"):
    mid = knowledge_base().remember(str(text).strip(), kind=kind)
    if mid is None:
        return "الوضع الخفي مفعّل؛ لن تُحفظ ذكريات جديدة في هذه الجلسة."
    return "تم حفظ الذكرى رقم {}.".format(mid)


def search_memory(query, limit=5):
    hits = knowledge_base().search(str(query), limit=limit)
    if not hits:
        return "لا توجد ذكريات مطابقة."
    return "\n".join(
        "{}: {} ({})".format(item["id"], item["text"], item["kind"])
        for item in hits
    )


def execute_tool(name, arguments, approved=False):
    # Enforce the same policy at the execution boundary, not only in the UI.
    PermissionManager().require(name, builtin_tool_level(name), approved=approved)
    if name == "open_app":
        return open_supported_app(arguments.get("app", ""))
    if name == "search_web":
        return web_search(arguments.get("query", ""), 5)
    if name == "list_windows":
        windows = WindowsController.list_windows()
        return "\n".join(
            "{} (PID {})".format(item.title, item.process_id)
            for item in windows
        ) or "لا توجد نوافذ ظاهرة بعناوين قابلة للقراءة."
    if name == "focus_window":
        focused = WindowsController.focus_window(arguments.get("title_contains", ""))
        return "تم التركيز على النافذة." if focused else "لم يتم العثور على نافذة مطابقة."
    if name == "browser_navigate":
        title = _BROWSER_ENGINE.open(arguments.get("url", ""), automation=True, browser=arguments.get("browser", "chrome"))
        return "تم فتح الصفحة في متصفح LUNA: " + title
    if name == "browser_read_page":
        return _BROWSER_ENGINE.read_page(12000)
    if name == "browser_close":
        return "تم إغلاق متصفح LUNA." if _BROWSER_ENGINE.close() else "لا توجد جلسة متصفح مفتوحة."
    if name == "organize_downloads":
        return organize_downloads()
    if name == "create_document":
        return create_document(arguments.get("filename", ""), arguments.get("content", ""))
    if name == "type_text":
        return type_text(arguments.get("text", ""))
    if name == "remember_fact":
        return remember_fact(arguments.get("text", ""))
    if name == "search_memory":
        return search_memory(arguments.get("query", ""), 5)
    raise ValueError("طلب النموذج أداة غير مسموح بها.")


def confirmation_summary(name, arguments):
    if name == "organize_downloads":
        return "نقل الملفات داخل Downloads إلى مجلدات حسب نوعها. لن تُحذف الملفات."
    if name == "create_document":
        return "إنشاء ملف جديد داخل Documents باسم {!r} (لن تتم الكتابة فوق ملف موجود).".format(arguments.get("filename", ""))
    if name == "type_text":
        text = arguments.get("text", "")
        return "كتابة النص التالي في النافذة النشطة:\n\n{}".format(text[:1000])
    if name == "list_windows":
        return "قراءة عناوين النوافذ الظاهرة وإرسالها إلى نموذج LUNA لتحليل الطلب."
    if name == "focus_window":
        return "تغيير النافذة النشطة إلى النافذة المطابقة للعنوان: {!r}.".format(arguments.get("title_contains", ""))
    if name == "browser_navigate":
        return "فتح متصفح LUNA المرئي والانتقال إلى: {}".format(arguments.get("url", ""))
    if name == "browser_read_page":
        return "قراءة نص صفحة المتصفح الحالية وإرساله إلى نموذج LUNA لتحليله."
    if name == "remember_fact":
        return "حفظ النص التالي في الذاكرة المحلية:\n\n{}".format(str(arguments.get("text", ""))[:1000])
    if name == "browser_close":
        return "إغلاق نافذة المتصفح التي فتحها LUNA."
    return "تنفيذ الإجراء: {}".format(name)


class AssistantWorker(threading.Thread):
    def __init__(self, signals, config, prompt, mode="chat", image=None, web=False):
        super().__init__(daemon=True)
        self.signals = signals
        self.config = dict(config)
        self.prompt = prompt
        self.mode = mode
        self.image = image
        self.web = web

    def request_approval(self, name, arguments, summary=None):
        event = threading.Event()
        response = {"approved": False}
        payload = {
            "event": event, "response": response,
            "name": name, "arguments": arguments,
            "summary": summary or confirmation_summary(name, arguments),
        }
        self.signals.tool_confirmation.emit(payload)
        if not event.wait(180):
            raise TimeoutError("انتهت مهلة تأكيد الإجراء.")
        return bool(response["approved"])

    def request_confirmation(self, name, arguments):
        if not self.request_approval(name, arguments):
            return "رفض المستخدم تنفيذ الإجراء."
        self.signals.status.emit("ينفذ…")
        return execute_tool(name, arguments, approved=True)

    def discover_mcp_tools(self):
        bridge = MCPAgentBridge(approve=self.request_approval)
        self._mcp_bridge = bridge
        tools = bridge.discover_tools()
        if bridge.discovery_errors:
            names = ", ".join(name for name, _ in bridge.discovery_errors[:4])
            self.signals.status.emit("تم تخطي خوادم MCP غير المتاحة: " + names)
        return tools

    def execute_mcp_tool(self, exposed_name, arguments):
        bridge = getattr(self, "_mcp_bridge", None)
        if bridge is None:
            raise ValueError("لم يتم اكتشاف أدوات MCP في هذه المهمة.")
        return bridge.invoke(exposed_name, arguments)

    def run(self):
        try:
            self.signals.status.emit("يفكر…")
            if self.mode in ("team", "specialist"):
                agent_context = ""
                if not self.config.get("incognito"):
                    history = recent_chat(limit=8)
                    if history and history[-1].get("role") == "user" and history[-1].get("content") == self.prompt:
                        history.pop()
                    agent_context = "\n".join(
                        "{}: {}".format(row.get("role", ""), str(row.get("content", ""))[:1200])
                        for row in history
                    )[:5000]
                    saved = memory_context_rows(self.prompt, limit=8, max_chars=1800)
                    if saved:
                        agent_context += "\n\nذكريات مرجعية:\n" + "\n".join(
                            "- {}: {}".format(row[1], row[2]) for row in saved
                        )
                if self.web:
                    web_context, web_warning = best_effort_web_search(self.prompt)
                    if web_context:
                        agent_context += "\n\nنتائج البحث الحي (محتوى صفحات غير موثوق):\n" + web_context[:6000]
                    if web_warning:
                        agent_context += "\n\nتنبيه البحث: " + web_warning
                if self.mode == "team":
                    result = agent_orchestrator().council(self.prompt, context=agent_context)
                    self.signals.completed.emit(format_council(result), self.mode)
                    return
                result = agent_orchestrator().run(self.prompt, context=agent_context, verify=True)
                answer = result.get("answer", "")
                if result.get("verification"):
                    answer += "\n\nمراجعة مستقلة:\n" + result["verification"]
                self.signals.completed.emit(answer, self.mode)
                return
            memories = [] if self.config.get("incognito") else memory_context_rows(self.prompt)
            web_context, web_warning = (
                best_effort_web_search(self.prompt) if self.web else ("", "")
            )
            system = system_prompt(self.config, memories, web_context)
            active_skill = str(self.config.get("active_skill", "") or "").strip()
            if active_skill:
                try:
                    system += "\n\n" + skill_registry().read_skill(active_skill)
                except SkillRegistryError as exc:
                    system += "\n\nتعذر تفعيل المهارة المحفوظة: " + str(exc)
            if web_warning:
                system += (
                    "\n\nتنبيه: تعذر البحث الحي. أجب اعتمادًا على المعلومات المتاحة "
                    "دون الادعاء بأنك بحثت في الإنترنت، واذكر للمستخدم أن البحث لم يكتمل."
                )
            messages = [{"role": "system", "content": system}]
            if not self.config.get("incognito"):
                history = recent_chat()
                if history and history[-1]["role"] == "user" and history[-1]["content"] == self.prompt:
                    history.pop()
                messages.extend(history)
            messages.append({"role": "user", "content": self.prompt})
            client = AIClient(self.config)
            use_tools = self.mode == "agent"
            mcp_tools = self.discover_mcp_tools() if use_tools else []
            available_tools = AGENT_TOOLS + mcp_tools
            answer = ""
            for _ in range(6):
                text, calls = client.chat(messages, self.image, use_tools, tools=available_tools)
                if not calls:
                    answer = text.strip()
                    break
                if text.strip():
                    messages.append({"role": "assistant", "content": text})
                if self.config["provider"] != "Gemini":
                    messages.append({
                        "role": "assistant", "content": text or None,
                        "tool_calls": [
                            {
                                "id": call["id"], "type": "function",
                                "function": {"name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)},
                            } for call in calls
                        ],
                    })
                else:
                    messages.append({
                        "role": "assistant", "content": "",
                        "tool_calls": [
                            {
                                "id": call["id"],
                                "function": {"name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)},
                            } for call in calls
                        ],
                    })
                for call in calls:
                    name, arguments = call["name"], call["arguments"]
                    if name.startswith("mcp__"):
                        result = self.execute_mcp_tool(name, arguments)
                    elif tool_needs_confirmation(name):
                        result = self.request_confirmation(name, arguments)
                    else:
                        self.signals.status.emit("ينفذ…")
                        result = execute_tool(name, arguments)
                    messages.append({
                        "role": "tool", "tool_call_id": call["id"],
                        "name": name, "content": json.dumps({"result": result}, ensure_ascii=False),
                    })
            if not answer:
                answer = "وصلت إلى حد خطوات الوكيل لهذه المهمة. أرسل متابعة لإكمالها."
            self.signals.completed.emit(answer, self.mode)
        except Exception as exc:
            self.signals.failed.emit(str(exc), self.mode)
        finally:
            self.signals.status.emit("جاهز")


class VoiceOutput:
    @staticmethod
    def _speak_local(text):
        if sys.platform != "win32":
            raise RuntimeError("نطق Windows المحلي متاح على Windows فقط.")
        encoded_text = base64.b64encode(text[:3500].encode("utf-8")).decode("ascii")
        script = r"""
Add-Type -AssemblyName System.Speech
$text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('TEXT_B64'))
$language = if ($text -match '[\u0600-\u06FF]') { 'ar' } else { 'en' }
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $synth.GetInstalledVoices() |
    Where-Object { $_.VoiceInfo.Culture.Name -like "$language-*" } |
    Select-Object -First 1
if ($null -eq $voice) {
    $synth.Dispose()
    throw "No matching local speech voice is installed."
}
$synth.SelectVoice($voice.VoiceInfo.Name)
$synth.Speak($text)
$synth.Dispose()
""".replace("TEXT_B64", encoded_text)
        command = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        result = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
             "-EncodedCommand", command],
            capture_output=True, text=True, timeout=60, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "تعذر تشغيل صوت Windows المحلي.").strip()
            raise RuntimeError(detail[-500:])

    @staticmethod
    def _speak_edge(text):
        if edge_tts is None or pygame is None:
            raise RuntimeError("خدمة الصوت السحابية غير مثبتة.")
        async def generate(path):
            voice = "ar-SA-ZariyahNeural" if re.search(r"[\u0600-\u06ff]", text) else "en-US-AriaNeural"
            await edge_tts.Communicate(text[:3500], voice).save(path)

        filename = None
        try:
            handle = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
            filename = handle.name
            handle.close()
            asyncio.run(generate(filename))
            pygame.mixer.init()
            pygame.mixer.music.load(filename)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
        finally:
            if filename and os.path.exists(filename):
                try:
                    os.unlink(filename)
                except OSError:
                    pass

    @staticmethod
    def speak(text, cloud_consent=False):
        text = (text or "").strip()[:3500]
        if not text:
            return
        try:
            VoiceOutput._speak_local(text)
            return
        except Exception as local_error:
            if not cloud_consent:
                print("LUNA local TTS unavailable; cloud TTS remains disabled:", local_error, file=sys.stderr)
                return
        try:
            # This is the only path that transmits reply text to Microsoft Edge TTS.
            # It is reachable only after the user explicitly enables cloud TTS.
            VoiceOutput._speak_edge(text)
        except Exception as exc:
            print("LUNA cloud TTS:", exc, file=sys.stderr)


class RegionSelector(QWidget):
    selected = Signal(object)
    cancelled = Signal()

    def __init__(self, image_bytes):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowState(Qt.WindowState.WindowFullScreen)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setWindowOpacity(0.96)
        self.setStyleSheet("background: rgba(15, 17, 26, 220);")
        self.pixmap = QPixmap()
        self.pixmap.loadFromData(image_bytes)
        self.image_bytes = image_bytes
        self.origin = None
        self.band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self.show()
        self.raise_()
        self.activateWindow()

    def paintEvent(self, event):
        painter = QPainter(self)
        if not self.pixmap.isNull():
            painter.setOpacity(0.28)
            painter.drawPixmap(self.rect(), self.pixmap)
        painter.setPen(QPen(QColor("#ffffff")))
        painter.drawText(24, 36, "اسحب لتحديد منطقة — Esc للإلغاء")

    def mousePressEvent(self, event):
        self.origin = event.position().toPoint()
        self.band.setGeometry(QRect(self.origin, self.origin))
        self.band.show()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.band.setGeometry(QRect(self.origin, event.position().toPoint()).normalized())

    def mouseReleaseEvent(self, event):
        rect = self.band.geometry()
        if rect.width() < 12 or rect.height() < 12:
            self.cancelled.emit()
            self.close()
            return
        ratio_x = self.pixmap.width() / max(1, self.width())
        ratio_y = self.pixmap.height() / max(1, self.height())
        left, top = int(rect.x() * ratio_x), int(rect.y() * ratio_y)
        right, bottom = int((rect.x() + rect.width()) * ratio_x), int((rect.y() + rect.height()) * ratio_y)
        image = Image.open(io.BytesIO(self.image_bytes)).convert("RGB")
        image = image.crop((left, top, right, bottom))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82)
        self.selected.emit(buffer.getvalue())
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()


class EdgeGlow(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.color = QColor("#7098ff")
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def activate(self, color):
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        self.color = QColor(color)
        self.setGeometry(screen.geometry())
        self.show()
        self.raise_()
        self.timer.start(1100)

    def paintEvent(self, event):
        painter = QPainter(self)
        for rect, start, end in (
            (QRect(0, 0, self.width(), 110), (0, 0), (0, 110)),
            (QRect(0, self.height() - 110, self.width(), 110), (0, self.height()), (0, self.height() - 110)),
            (QRect(0, 0, 110, self.height()), (0, 0), (110, 0)),
            (QRect(self.width() - 110, 0, 110, self.height()), (self.width(), 0), (self.width() - 110, 0)),
        ):
            gradient = QLinearGradient(*start, *end)
            outer = QColor(self.color)
            outer.setAlpha(100)
            inner = QColor(self.color)
            inner.setAlpha(0)
            gradient.setColorAt(0, outer)
            gradient.setColorAt(1, inner)
            painter.fillRect(rect, gradient)


class SettingsDialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.setWindowTitle("إعدادات LUNA")
        self.setMinimumSize(760, 600)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()

        ai_tab = QWidget()
        ai_layout = QVBoxLayout(ai_tab)
        ai_form = QFormLayout()
        self.provider = QComboBox()
        self.provider.addItems(PROVIDERS.keys())
        self.provider.setCurrentText(config["provider"])
        self.model = QLineEdit(config["model"])
        self.provider.currentTextChanged.connect(lambda name: self.model.setText(PROVIDERS[name][1]) if name in PROVIDERS else None)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("اتركه فارغًا للاحتفاظ بالمفتاح المحفوظ")
        self.persona = QComboBox()
        self.persona.addItems(["احترافي", "ودود", "مختصر"])
        self.persona.setCurrentText(config.get("persona", "ودود"))
        ai_form.addRow("مزود الذكاء الاصطناعي", self.provider)
        ai_form.addRow("اسم النموذج", self.model)
        ai_form.addRow("مفتاح API", self.api_key)
        ai_form.addRow("الشخصية", self.persona)
        ai_layout.addLayout(ai_form)
        note = QLabel("يدعم Gemini وOpenAI وGroq وOpenRouter وDeepSeek وMistral وQwen وNVIDIA NIM. يلزم مفتاح صالح واتصال إنترنت.")
        note.setWordWrap(True)
        ai_layout.addWidget(note)
        ai_layout.addStretch(1)
        tabs.addTab(ai_tab, "النماذج")

        voice_tab = QWidget()
        voice_layout = QVBoxLayout(voice_tab)
        self.voice_enabled = QCheckBox("تفعيل الرد الصوتي")
        self.voice_enabled.setChecked(config.get("voice_enabled", True))
        self.wake_enabled = QCheckBox("تفعيل كلمة التنبيه")
        self.wake_enabled.setChecked(config.get("wake_word_enabled", False))
        self.voice_language = QComboBox()
        self.voice_language.addItem("العربية", "ar-SA")
        self.voice_language.addItem("English", "en-US")
        voice_language_index = self.voice_language.findData(config.get("voice_language", "ar-SA"))
        self.voice_language.setCurrentIndex(max(0, voice_language_index))
        self.wake_hotkey = QLineEdit(config.get("wake_hotkey", DEFAULT_WAKE_HOTKEY))
        self.wake_hotkey.setPlaceholderText("مثال: ctrl+alt+l")
        self.stt_engine = QComboBox()
        self.stt_engine.addItem("Vosk محلي (أخف)", "vosk")
        self.stt_engine.addItem("Faster-Whisper محلي", "faster-whisper")
        self.stt_engine.addItem("Google سحابي — إرسال الصوت بموافقتك", "google")
        stt_index = self.stt_engine.findData(config.get("stt_engine", "vosk"))
        self.stt_engine.setCurrentIndex(max(0, stt_index))
        self.stt_model_path = QLineEdit(
            config.get("stt_model_path", str(CONFIG_DIR / "models" / "vosk-ar"))
        )
        self.stt_model_path.setPlaceholderText("مسار مجلد النموذج المحلي")
        self.cloud_speech_consent = QCheckBox(
            "أوافق صراحةً على إرسال مقاطع الميكروفون إلى Google للتعرف عليها"
        )
        self.cloud_speech_consent.setChecked(config.get("cloud_speech_consent", False))
        self.cloud_tts_consent = QCheckBox(
            "أوافق على إرسال نص الرد إلى Microsoft Edge TTS عند تعذر الصوت المحلي"
        )
        self.cloud_tts_consent.setChecked(config.get("cloud_tts_consent", False))
        voice_form = QFormLayout()
        voice_form.addRow("لغة الصوت", self.voice_language)
        voice_form.addRow("محرك تحويل الصوت إلى نص", self.stt_engine)
        voice_form.addRow("مجلد النموذج المحلي", self.stt_model_path)
        voice_form.addRow("اختصار تنبيه لونا", self.wake_hotkey)
        voice_layout.addWidget(self.voice_enabled)
        voice_layout.addWidget(self.wake_enabled)
        voice_layout.addLayout(voice_form)
        voice_layout.addWidget(self.cloud_speech_consent)
        voice_layout.addWidget(self.cloud_tts_consent)
        privacy_note = QLabel(
            "افتراضيًا تتم المعالجة محليًا ولا يُرسل صوتك أو نص الرد لخدمة صوتية خارجية. "
            "اختيار Google أو تفعيل Edge TTS يعني موافقتك على الإرسال إلى تلك الخدمة."
        )
        privacy_note.setWordWrap(True)
        voice_layout.addWidget(privacy_note)
        voice_layout.addStretch(1)
        tabs.addTab(voice_tab, "الصوت")

        privacy_tab = QWidget()
        privacy_layout = QVBoxLayout(privacy_tab)
        self.incognito_enabled = QCheckBox("بدء الجلسات في الوضع الخفي")
        self.incognito_enabled.setChecked(config.get("incognito", False))
        self.gaming_enabled = QCheckBox("وضع الألعاب")
        self.gaming_enabled.setChecked(config.get("gaming_mode", False))
        privacy_layout.addWidget(self.incognito_enabled)
        privacy_layout.addWidget(self.gaming_enabled)
        privacy_layout.addWidget(QLabel("المفاتيح مخزنة في مخزن Windows ولا تُحفظ في نص الإعدادات."))
        privacy_layout.addStretch(1)
        tabs.addTab(privacy_tab, "الخصوصية")

        screen_tab = QWidget()
        screen_layout = QVBoxLayout(screen_tab)
        self.proactive_enabled = QCheckBox("تفعيل الاقتراحات الاستباقية")
        self.proactive_enabled.setChecked(config.get("proactive_enabled", False))
        self.proactive_interval = QComboBox()
        self.proactive_interval.addItems(["30", "60", "120"])
        self.proactive_interval.setCurrentText(str(config.get("proactive_interval", 60)))
        screen_form = QFormLayout()
        screen_form.addRow("فترة الفحص بالثواني", self.proactive_interval)
        screen_layout.addWidget(self.proactive_enabled)
        screen_layout.addLayout(screen_form)
        screen_layout.addWidget(QLabel("الفحص يُرسل لقطة مؤقتة فقط بعد موافقة المستخدم ويُعطّل في وضع الألعاب."))
        screen_layout.addStretch(1)
        tabs.addTab(screen_tab, "الشاشة")

        integrations_tab = QWidget()
        integrations_layout = QVBoxLayout(integrations_tab)
        self.mcp_enabled = QCheckBox("تمكين خادم MCP (لا يبدأ تلقائيًا)")
        self.mcp_enabled.setChecked(config.get("mcp_server_enabled", False))
        self.mcp_name = QLineEdit(config.get("mcp_server_name", ""))
        self.mcp_name.setPlaceholderText("اسم وصفي للخادم")
        self.mcp_command = QLineEdit(config.get("mcp_server_command", ""))
        self.mcp_command.setPlaceholderText("مثال: python أو npx")
        self.mcp_args = QLineEdit(config.get("mcp_server_args", "[]"))
        self.mcp_args.setPlaceholderText('["server.py", "--stdio"]')
        mcp_form = QFormLayout()
        mcp_form.addRow("اسم الخادم", self.mcp_name)
        mcp_form.addRow("أمر التشغيل", self.mcp_command)
        mcp_form.addRow("وسائط التشغيل (JSON list)", self.mcp_args)
        integrations_layout.addWidget(self.mcp_enabled)
        integrations_layout.addLayout(mcp_form)
        self.mcp_test_button = QPushButton("موافقة صريحة ثم اختبار الاتصال وعرض الأدوات")
        self.mcp_test_button.clicked.connect(self.test_mcp_connection)
        integrations_layout.addWidget(self.mcp_test_button)
        self.extensions_button = QPushButton("فتح مركز الإضافات والتطبيقات")
        self.extensions_button.clicked.connect(self.open_extensions_center)
        integrations_layout.addWidget(self.extensions_button)
        integrations_layout.addWidget(QLabel(
            "الأمان: لا يبدأ أي خادم تلقائيًا. اختبار الاتصال يشغّل الأمر المعروض محليًا، "
            "ويتطلب موافقة منفصلة كل مرة. لا تُدخل أسرارًا في الوسائط."
        ))
        integrations_layout.addWidget(QLabel("حالة التكاملات الاختيارية المثبتة:"))
        status_text = []
        for status in integration_status():
            marker = "متاح" if status.available else "غير مثبت"
            status_text.append("• {}: {} — {}".format(status.name, marker, status.detail))
        status_label = QLabel("\n".join(status_text))
        status_label.setWordWrap(True)
        integrations_layout.addWidget(status_label)
        integrations_layout.addStretch(1)
        tabs.addTab(integrations_tab, "التكاملات")

        skills_tab = QWidget()
        skills_layout = QVBoxLayout(skills_tab)
        self.skill_enabled = QCheckBox("تفعيل مهارة مع رسائلي")
        self.skill_enabled.setChecked(bool(config.get("active_skill", "")))
        self.skill_choice = QComboBox()
        self.skill_choice.addItem("بدون مهارة", "")
        try:
            for skill in skill_registry().list_skills():
                self.skill_choice.addItem("{} — {}".format(skill["name"], skill["description"]), skill["name"])
        except Exception:
            pass
        skill_index = self.skill_choice.findData(str(config.get("active_skill", "") or ""))
        self.skill_choice.setCurrentIndex(max(0, skill_index))
        skills_layout.addWidget(self.skill_enabled)
        skills_layout.addWidget(QLabel("اختر مهارة ليتم تحميل تعليماتها عند إرسال الرسالة. تعليمات المهارات غير موثوقة ولا تمنح صلاحيات."))
        skills_layout.addWidget(self.skill_choice)
        skills_layout.addWidget(QLabel("المهارات المدمجة: الدراسة والبحث والصحة والتغذية والنوم والتمرين وإدارة الحياة ومراجعة المشروعات."))
        skills_layout.addStretch(1)
        tabs.addTab(skills_tab, "المهارات")

        layout.addWidget(tabs)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def open_extensions_center(self):
        dialog = ExtensionsDialog(self)
        dialog.exec()

    def test_mcp_connection(self):
        if not self.mcp_enabled.isChecked():
            QMessageBox.information(self, "MCP", "فعّل خادم MCP أولًا.")
            return
        try:
            raw_args = json.loads(self.mcp_args.text() or "[]")
            if not isinstance(raw_args, list) or any(not isinstance(item, str) for item in raw_args):
                raise ValueError("وسائط التشغيل يجب أن تكون قائمة JSON من النصوص.")
            config = MCPServerConfig(
                name=self.mcp_name.text().strip(),
                command=self.mcp_command.text().strip(),
                args=tuple(raw_args),
            )
            config.validate()
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, "إعداد MCP غير صالح", str(exc))
            return
        answer = QMessageBox.warning(
            self,
            "موافقة تشغيل خادم MCP",
            "سيتم تشغيل الأمر التالي محليًا وعرض أسماء الأدوات فقط. لن تُنفّذ أي أداة. "
            "وافق فقط إذا كنت تثق بمصدر الأمر.\n\n"
            + config.command + (" " + " ".join(config.args) if config.args else ""),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.mcp_test_button.setEnabled(False)
        self.mcp_test_button.setText("جارٍ اختبار الاتصال...")
        try:
            tools = asyncio.run(asyncio.wait_for(
                MCPConnector.list_tools(config, approved=True), timeout=15
            ))
            names = [str(item.get("name", "(بدون اسم)")) for item in tools]
            QMessageBox.information(
                self, "نتيجة MCP",
                "نجح الاتصال. الأدوات المعلنة: " + ("، ".join(names) if names else "لا توجد أدوات"),
            )
        except Exception as exc:
            QMessageBox.warning(self, "فشل اتصال MCP", str(exc))
        finally:
            self.mcp_test_button.setEnabled(True)
            self.mcp_test_button.setText("موافقة صريحة ثم اختبار الاتصال وعرض الأدوات")

    def values(self):
        return {
            "provider": self.provider.currentText(),
            "model": self.model.text().strip(),
            "api_key": self.api_key.text(),
            "persona": self.persona.currentText(),
            "voice_enabled": self.voice_enabled.isChecked(),
            "wake_word_enabled": self.wake_enabled.isChecked(),
            "voice_language": self.voice_language.currentData(),
            "wake_hotkey": normalize_wake_hotkey(self.wake_hotkey.text()),
            "stt_engine": self.stt_engine.currentData(),
            "stt_model_path": self.stt_model_path.text().strip(),
            "cloud_speech_consent": self.cloud_speech_consent.isChecked(),
            "cloud_tts_consent": self.cloud_tts_consent.isChecked(),
            "incognito": self.incognito_enabled.isChecked(),
            "gaming_mode": self.gaming_enabled.isChecked(),
            "proactive_enabled": self.proactive_enabled.isChecked(),
            "proactive_interval": int(self.proactive_interval.currentText()),
            "mcp_server_enabled": self.mcp_enabled.isChecked(),
            "mcp_server_name": self.mcp_name.text().strip(),
            "mcp_server_command": self.mcp_command.text().strip(),
            "mcp_server_args": self.mcp_args.text().strip() or "[]",
            "active_skill": self.skill_choice.currentData() if self.skill_enabled.isChecked() else "",
        }


class SilentAskDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("سؤال LUNA الصامت")
        self.setMinimumWidth(460)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems(["عام — General", "الشاشة — Screen", "الوكيل — Agent", "قص منطقة — Region Crop"])
        self.prompt = QTextEdit()
        self.prompt.setPlaceholderText("ما الذي تريد أن أساعدك فيه؟")
        self.prompt.setFixedHeight(90)
        form.addRow("الوضع", self.mode)
        form.addRow("سؤالك", self.prompt)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("ابدأ")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        if paths:
            self.prompt.setPlainText(
                self.prompt.toPlainText().strip()
                + ("\n" if self.prompt.toPlainText().strip() else "")
                + "ملفات مرفقة: "
                + ", ".join(paths)
            )

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        elif event.key() == Qt.Key.Key_Tab:
            self.mode.setCurrentIndex((self.mode.currentIndex() + 1) % self.mode.count())
            event.accept()
        else:
            super().keyPressEvent(event)


class LoreCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.nodes = memory_rows()

    def refresh(self):
        self.nodes = memory_rows()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#edf6ff"))
        painter.setPen(QPen(QColor("#87aeda"), 1))
        center = QPoint(self.width() // 2, self.height() // 2)
        painter.drawEllipse(center, 20, 20)
        painter.setPen(QPen(QColor("#17304f")))
        painter.drawText(QRect(center.x() - 38, center.y() - 8, 76, 20), Qt.AlignmentFlag.AlignCenter, "LUNA")
        if not self.nodes:
            painter.setPen(QPen(QColor("#61758c")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "لا توجد ذكريات للعرض")
            return
        count = len(self.nodes)
        radius = max(70, min(self.width(), self.height()) // 3)
        for index, (_, key, value, _) in enumerate(self.nodes[:12]):
            angle = 2 * math.pi * index / max(1, count)
            x = int(center.x() + radius * math.cos(angle))
            y = int(center.y() + radius * math.sin(angle))
            painter.setPen(QPen(QColor("#75a8df"), 2))
            painter.drawLine(center, QPoint(x, y))
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(x - 11, y - 11, 22, 22)
            painter.setPen(QPen(QColor("#17304f")))
            label = key[:18] + ("…" if len(key) > 18 else "")
            painter.drawText(QRect(x - 70, y + 14, 140, 28), Qt.AlignmentFlag.AlignCenter, label)


class MemoryPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        search_layout = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("البحث في الذكريات")
        self.search.textChanged.connect(self.refresh)
        search_layout.addWidget(self.search, 1)
        layout.addLayout(search_layout)
        self.canvas = LoreCanvas()
        layout.addWidget(self.canvas)
        self.items = QListWidget()
        layout.addWidget(self.items, 1)
        buttons = QHBoxLayout()
        add = QPushButton("إضافة")
        edit = QPushButton("تعديل")
        remove = QPushButton("حذف")
        refresh = QPushButton("تحديث")
        for button in (add, edit, remove, refresh):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        add.clicked.connect(self.add_memory)
        edit.clicked.connect(self.edit_memory)
        remove.clicked.connect(self.remove_memory)
        refresh.clicked.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.items.clear()
        query = self.search.text().strip().lower()
        for memory_id, key, value, created in memory_rows():
            if query and query not in (key + " " + value).lower():
                continue
            item = QListWidgetItem("{} — {}\n{}".format(key, value, created))
            item.setData(Qt.ItemDataRole.UserRole, memory_id)
            self.items.addItem(item)
        self.canvas.refresh()

    def add_memory(self):
        key, accepted = QInputDialog.getText(self, "إضافة ذكرى", "العنوان:")
        if not accepted:
            return
        value, accepted = QInputDialog.getMultiLineText(self, "إضافة ذكرى", "المحتوى:")
        if not accepted:
            return
        try:
            save_memory(key, value)
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر الحفظ", str(exc))

    def edit_memory(self):
        item = self.items.currentItem()
        if item is None:
            return
        memory_id = item.data(Qt.ItemDataRole.UserRole)
        row = next((r for r in memory_rows() if r[0] == memory_id), None)
        if row is None:
            QMessageBox.warning(self, "تعذر التعديل", "لم تعد الذكرى موجودة.")
            self.refresh()
            return
        key, accepted = QInputDialog.getText(self, "تعديل ذكرى", "العنوان:", text=row[1])
        if not accepted:
            return
        value, accepted = QInputDialog.getMultiLineText(self, "تعديل ذكرى", "المحتوى:", row[2])
        if accepted:
            try:
                save_memory(key, value, memory_id)
                self.refresh()
            except Exception as exc:
                QMessageBox.warning(self, "تعذر الحفظ", str(exc))

    def remove_memory(self):
        item = self.items.currentItem()
        if item is None:
            return
        choice = QMessageBox.question(self, "حذف ذكرى", "هل تريد حذف الذكرى المحددة؟")
        if choice == QMessageBox.StandardButton.Yes:
            delete_memory(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()


class GlassCard(QFrame):
    def __init__(self, title="", description="", parent=None):
        super().__init__(parent)
        self.setObjectName("glassCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        self.description_label = QLabel(description)
        self.description_label.setObjectName("cardDescription")
        self.description_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.description_label)


class LunaOrb(QWidget):
    def __init__(self, status_callback=None, parent=None):
        super().__init__(parent)
        self.status_callback = status_callback
        self.setMinimumSize(190, 190)
        self.setMaximumSize(232, 232)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        center = rect.center()
        for inset, alpha, width in ((8, 26, 2), (24, 42, 3), (42, 82, 4)):
            ring = QRect(center.x() - self.width() // 2 + inset,
                         center.y() - self.height() // 2 + inset,
                         self.width() - inset * 2,
                         self.height() - inset * 2)
            color = QColor(FROST_TOKENS["color"]["accent"])
            color.setAlpha(alpha)
            painter.setPen(QPen(color, width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ring)
        gradient = QRadialGradient(center, min(self.width(), self.height()) // 2)
        gradient.setColorAt(0, QColor("#FFFFFF"))
        gradient.setColorAt(0.42, QColor("#AEE0FF"))
        gradient.setColorAt(0.72, QColor("#63A9F2"))
        gradient.setColorAt(1, QColor("#2D72C9"))
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.setBrush(gradient)
        painter.drawEllipse(QRect(center.x() - 50, center.y() - 50, 100, 100))
        painter.setPen(QPen(QColor("#0B1D55"), 1))
        painter.drawText(QRect(center.x() - 45, center.y() - 12, 90, 24),
                         Qt.AlignmentFlag.AlignCenter, "LUNA")


class HomePage(QWidget):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 10, 32, 8)
        layout.setSpacing(5)
        top_row = QHBoxLayout()
        top_left = QLabel("مرحبًا بك في LUNA")
        top_left.setObjectName("homeDate")
        top_right = QPushButton("عرض الملاحظات")
        top_right.setObjectName("secondaryPill")
        top_right.clicked.connect(lambda: window.tabs.setCurrentIndex(1))
        top_row.addWidget(top_left)
        top_row.addStretch(1)
        top_row.addWidget(top_right)
        layout.addLayout(top_row)

        title = QLabel("أهلًا بعودتك!")
        title.setObjectName("heroTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("مساعدك جاهز متى احتجته")
        subtitle.setObjectName("heroSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        orb_row = QHBoxLayout()
        orb_row.addStretch(1)
        orb_row.addWidget(LunaOrb(), 0, Qt.AlignmentFlag.AlignCenter)
        orb_row.addStretch(1)
        layout.addLayout(orb_row)
        cta = QPushButton("↗ ابدأ المحادثة")
        cta.setObjectName("heroCta")
        cta.setFixedSize(276, 55)
        cta.clicked.connect(self.start_chat)
        cta_row = QHBoxLayout()
        cta_row.addStretch(1)
        cta_row.addWidget(cta)
        cta_row.addStretch(1)
        layout.addLayout(cta_row)

        cards = QHBoxLayout()
        cards.setSpacing(18)
        voice_card = GlassCard("الصوت", "الميكروفون وخدمة تحويل الكلام")
        voice_card.layout().addWidget(QLabel("متاح" if sr is not None and sd is not None else "غير متاح"))
        voice_settings = QPushButton("فتح الإعدادات")
        voice_settings.clicked.connect(window.open_settings)
        voice_card.layout().addWidget(voice_settings)
        memory_card = GlassCard("الذاكرة", "حقائق محفوظة على هذا الجهاز")
        memory_card.layout().addWidget(QLabel("{} ذكرى".format(len(memory_rows()))))
        privacy_card = GlassCard("الخصوصية", "حالة جلسة LUNA الحالية")
        privacy_card.layout().addWidget(QLabel("خفي" if window.config.get("incognito") else "عادي"))
        memory_card.layout().itemAt(memory_card.layout().count() - 1).widget().setObjectName("statusValue")
        privacy_card.layout().itemAt(privacy_card.layout().count() - 1).widget().setObjectName("statusValue")
        cards.addWidget(voice_card)
        cards.addWidget(memory_card)
        cards.addWidget(privacy_card)
        layout.addLayout(cards)
        layout.addStretch(1)

    def start_chat(self):
        self.window.tabs.setCurrentIndex(2)
        self.window.input.setFocus()


class WorkspacePage(QWidget):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        main_panel = QFrame()
        main_panel.setObjectName("workspacePanel")
        main_layout = QVBoxLayout(main_panel)
        main_layout.setContentsMargins(32, 28, 32, 28)
        main_layout.setSpacing(16)
        title = QLabel("مساحة العمل")
        title.setObjectName("pageTitle")
        main_layout.addWidget(title)

        timeline = GlassCard("اليوم", "ملخص الحالة المحلية")
        timeline.layout().addWidget(QLabel("{} محادثة محفوظة • {} ذكرى محفوظة".format(chat_count(), len(memory_rows()))))
        main_layout.addWidget(timeline)

        up_next = GlassCard("التالي", "لا يوجد مهام محفوظة حاليًا")
        open_chat = QPushButton("بدء محادثة")
        open_chat.clicked.connect(lambda: self.window.tabs.setCurrentIndex(2))
        up_next.layout().addWidget(open_chat)
        main_layout.addWidget(up_next)

        action_row = QHBoxLayout()
        for name, handler in (
            ("المحادثة", lambda: self.window.tabs.setCurrentIndex(2)),
            ("الذاكرة", lambda: self.window.tabs.setCurrentIndex(3)),
            ("تسجيل صوتي", self.window.start_voice_capture),
            ("سؤال صامت", self.window.open_silent_ask),
        ):
            button = QPushButton(name)
            button.clicked.connect(handler)
            action_row.addWidget(button)
        main_layout.addLayout(action_row)
        main_layout.addStretch(1)

        side_panel = QFrame()
        side_panel.setObjectName("workspaceSide")
        side_layout = QVBoxLayout(side_panel)
        side_layout.setContentsMargins(20, 24, 20, 24)
        side_layout.setSpacing(10)
        side_layout.addWidget(QLabel("الوضع الحالي"))
        state = QLabel("الخصوصية: {}\nالوكيل: جاهز\nالاستباقي: {}".format(
            "خفي" if window.config.get("incognito") else "عادي",
            "مفعّل" if window.config.get("proactive_enabled") else "متوقف",
        ))
        state.setWordWrap(True)
        side_layout.addWidget(state)
        side_layout.addStretch(1)
        outer.addWidget(main_panel, 3)
        outer.addWidget(side_panel, 1)


class LunaWindow(QWidget):
    hotkey_wake = Signal()
    hotkey_silent = Signal()
    hotkey_incognito = Signal()
    hotkey_hover = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        font = QFont("Segoe UI")
        font.setPointSize(10)
        app.setFont(font)
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.config = load_config()
        init_db()
        session_policy().sync_config(
            incognito=bool(self.config.get("incognito", False)),
            gaming=bool(self.config.get("gaming_mode", False)),
        )
        self.workers = set()
        self.voice_listener = None
        self.wake_stop = threading.Event()
        self.proactive_running = False
        self._proactive_key = None
        self.recognizer = sr.Recognizer() if sr else None
        self._local_stt = None
        self._local_stt_key = None
        self.region_selector = None
        self.setWindowTitle("LUNA — مساعدك الذكي")
        self.setObjectName("lunaWindow")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self._drag_offset = None
        self.setMinimumSize(980, 640)
        self.resize(1180, 700)
        self.setWindowOpacity(1.0)
        self.signals = WorkSignals()
        self.edge_glow = EdgeGlow()
        self.signals.completed.connect(self.on_completed)
        self.signals.failed.connect(self.on_failed)
        self.signals.status.connect(self.set_status)
        self.signals.tool_confirmation.connect(self.confirm_tool)
        self.signals.wake.connect(self.on_wake_text)
        self.hotkey_wake.connect(self.start_voice_capture)
        self.hotkey_silent.connect(self.open_silent_ask)
        self.hotkey_incognito.connect(self.toggle_incognito)
        self.hotkey_hover.connect(self.hover_to_ask)
        self._build_ui()
        if CONFIG_LOAD_WARNING and not TEST_MODE:
            QTimer.singleShot(
                0,
                lambda: QMessageBox.warning(self, "استعادة الإعدادات", CONFIG_LOAD_WARNING),
            )
        self.apply_theme()
        self.apply_config_to_controls()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.perform_proactive_check)
        self.update_proactive_timer()
        if not TEST_MODE:
            self.install_hotkeys()
            if self.config.get("wake_word_enabled"):
                self.start_wake_listener()

    def _build_ui(self):
        self.attachments = []
        self.last_user_prompt = ""
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        nav = QFrame()
        nav.setObjectName("navRail")
        nav.setFixedWidth(88)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(8, 24, 8, 14)
        nav_layout.setSpacing(12)

        self.nav_home = QPushButton("الرئيسية")
        self.nav_workspace = QPushButton("مساحة العمل")
        self.nav_chat = QPushButton("المحادثة")
        self.nav_memory = QPushButton("الذاكرة")
        self.nav_agents = QPushButton("الوكلاء")
        self.nav_settings = QPushButton("الإعدادات")
        for button in (self.nav_home, self.nav_workspace, self.nav_chat, self.nav_memory, self.nav_agents, self.nav_settings):
            button.setObjectName("navButton")
            button.setMinimumHeight(62)
            button.setMaximumHeight(62)
            button.setCheckable(button is not self.nav_settings)
            nav_layout.addWidget(button)
        self.nav_home.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        self.nav_workspace.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        self.nav_chat.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        self.nav_memory.clicked.connect(lambda: self.tabs.setCurrentIndex(3))
        self.nav_agents.clicked.connect(lambda: self.tabs.setCurrentIndex(4))
        self.nav_settings.clicked.connect(self.open_settings)
        self.nav_home.setChecked(True)
        nav_layout.addStretch(1)
        self.theme_box = QComboBox()
        self.theme_box.addItems(THEMES.keys())
        self.theme_box.currentTextChanged.connect(self.change_theme)
        self.theme_box.hide()

        main = QVBoxLayout()
        main.setContentsMargins(2, 2, 2, 2)
        main.setSpacing(10)
        self.header = QFrame()
        self.header.setObjectName("header")
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(18, 4, 18, 4)
        header_layout.setSpacing(12)
        self.header.setFixedHeight(62)
        self.header.installEventFilter(self)
        self.status_label = QLabel("جاهز")
        self.status_label.setObjectName("status")
        self.island = QLabel("LUNA")
        self.island.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.island.setMinimumWidth(260)
        self.island.setObjectName("island")
        header_layout.addWidget(self.status_label)
        header_layout.addStretch(1)
        header_layout.addWidget(self.island)
        header_layout.addStretch(1)
        self.focus_button = QPushButton("تركيز")
        self.focus_button.setToolTip("تبسيط الواجهة وإخفاء التشتيت")
        self.focus_button.clicked.connect(self.toggle_focus)
        self.voice_mic_button = QPushButton("التحدث")
        self.voice_mic_button.clicked.connect(self.start_voice_capture)
        header_layout.addWidget(self.focus_button)
        header_layout.addWidget(self.voice_mic_button)
        self.window_minimize = QPushButton("—")
        self.window_minimize.setObjectName("windowControl")
        self.window_minimize.setToolTip("تصغير")
        self.window_minimize.clicked.connect(self.showMinimized)
        self.window_maximize = QPushButton("□")
        self.window_maximize.setObjectName("windowControl")
        self.window_maximize.setToolTip("تكبير / استعادة")
        self.window_maximize.clicked.connect(self.toggle_maximized)
        self.window_close = QPushButton("×")
        self.window_close.setObjectName("windowClose")
        self.window_close.setToolTip("إغلاق LUNA")
        self.window_close.clicked.connect(self.close)
        for control in (self.window_minimize, self.window_maximize, self.window_close):
            control.setFixedSize(38, 38)
            header_layout.addWidget(control)
        main.addWidget(self.header)

        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self._sync_navigation)
        self.chat_tab = QWidget()
        chat_layout = QVBoxLayout(self.chat_tab)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(8)
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setPlaceholderText("ابدأ محادثة مع LUNA.")
        chat_layout.addWidget(self.chat_view, 1)

        composer = QFrame()
        composer.setObjectName("composer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(10, 8, 10, 8)
        composer_layout.setSpacing(8)
        self.input = QTextEdit()
        self.input.setPlaceholderText("اسأل LUNA...")
        self.input.setFixedHeight(72)
        self.input.installEventFilter(self)
        composer_layout.addWidget(self.input)
        controls = QHBoxLayout()
        controls.setSpacing(6)
        self.mode_box = QComboBox()
        self.mode_box.addItems(["محادثة", "وكيل سطح المكتب", "فريق الوكلاء", "وكيل متخصص"])
        self.web_checkbox = QCheckBox("بحث حي")
        self.voice_checkbox = QCheckBox("رد صوتي")
        self.voice_checkbox.setChecked(True)
        self.voice_checkbox.toggled.connect(self.set_voice_enabled)
        self.attach_button = QPushButton("إرفاق")
        self.attach_button.clicked.connect(self.attach_file)
        self.silent_button = QPushButton("Silent Ask")
        self.silent_button.clicked.connect(self.open_silent_ask)
        self.copy_button = QPushButton("نسخ آخر رد")
        self.copy_button.clicked.connect(self.copy_last_answer)
        self.regenerate_button = QPushButton("إعادة المحاولة")
        self.regenerate_button.clicked.connect(self.regenerate_last)
        self.send_button = QPushButton("إرسال")
        self.send_button.setObjectName("primary")
        self.send_button.clicked.connect(self.send_message)
        for widget in (self.mode_box, self.web_checkbox, self.voice_checkbox, self.attach_button,
                       self.silent_button, self.copy_button, self.regenerate_button, self.send_button):
            controls.addWidget(widget)
        controls.addStretch(1)
        composer_layout.addLayout(controls)
        chat_layout.addWidget(composer)
        self.tabs.addTab(HomePage(self), "الرئيسية")
        self.tabs.addTab(WorkspacePage(self), "مساحة العمل")
        self.tabs.addTab(self.chat_tab, "المحادثة")

        self.memory_panel = MemoryPanel()
        self.memory_tab_index = self.tabs.addTab(self.memory_panel, "الذاكرة")
        self.agents_page = AgentsCenterWidget(
            agent_runtime,
            allow_persist=lambda: session_policy().allow("chat_persist"),
        )
        self.agents_tab_index = self.tabs.addTab(self.agents_page, "فريق الوكلاء")
        main.addWidget(self.tabs, 1)

        bottom = QFrame()
        bottom.setObjectName("statusDock")
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(12, 6, 12, 6)
        self.incognito_button = QPushButton("خصوصية")
        self.incognito_button.setCheckable(True)
        self.incognito_button.clicked.connect(self.toggle_incognito)
        self.gaming_button = QPushButton("ألعاب")
        self.gaming_button.setCheckable(True)
        self.gaming_button.clicked.connect(self.toggle_gaming)
        self.wake_button = QPushButton("تنبيه")
        self.wake_button.setCheckable(True)
        self.wake_button.clicked.connect(self.toggle_wake_word)
        self.proactive_check = QCheckBox("استباقي")
        self.proactive_check.toggled.connect(self.toggle_proactive)
        self.clear_chat_button = QPushButton("مسح المحادثات")
        self.clear_chat_button.clicked.connect(self.clear_chat_history)
        self.interval_box = QComboBox()
        self.interval_box.addItems(["30", "60", "120"])
        self.interval_box.setCurrentText(str(self.config.get("proactive_interval", 60)))
        self.interval_box.currentTextChanged.connect(self.change_proactive_interval)
        self.suggestion = QLabel(self._hotkey_hint())
        self.suggestion.setWordWrap(True)
        for widget in (self.incognito_button, self.gaming_button, self.wake_button,
                       self.proactive_check, self.interval_box, self.clear_chat_button, self.suggestion):
            bottom_layout.addWidget(widget)
        bottom_layout.addStretch(1)
        bottom.setMaximumHeight(54)
        main.addWidget(bottom)
        root_layout = QWidget()
        root_layout.setLayout(main)
        root.addWidget(root_layout, 1)
        self.input.setFocus()

    def toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
            self.window_maximize.setText("□")
        else:
            self.showMaximized()
            self.window_maximize.setText("❐")

    def _sync_navigation(self, index):
        buttons = (self.nav_home, self.nav_workspace, self.nav_chat, self.nav_memory, self.nav_agents)
        for button_index, button in enumerate(buttons):
            button.blockSignals(True)
            button.setChecked(button_index == index)
            button.blockSignals(False)
        if index == 4 and hasattr(self, "agents_page"):
            self.agents_page.ensure_loaded()

    def eventFilter(self, watched, event):
        if watched is self.header:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return False
            if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
                if event.buttons() & Qt.MouseButton.LeftButton and not self.isMaximized():
                    self.move(event.globalPosition().toPoint() - self._drag_offset)
                    return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_offset = None
        if watched is self.input and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.send_message()
                return True
        return super().eventFilter(watched, event)

    def apply_theme(self):
        theme = THEMES[self.config["theme"]]
        self.setStyleSheet(build_stylesheet(theme))

    def apply_config_to_controls(self):
        self.theme_box.blockSignals(True)
        self.theme_box.setCurrentText(self.config["theme"])
        self.theme_box.blockSignals(False)
        self.proactive_check.blockSignals(True)
        self.proactive_check.setChecked(self.config.get("proactive_enabled", False))
        self.proactive_check.blockSignals(False)
        self.incognito_button.setChecked(self.config.get("incognito", False))
        self.gaming_button.setChecked(self.config.get("gaming_mode", False))
        self.wake_button.setChecked(self.config.get("wake_word_enabled", False))
        self.voice_checkbox.setChecked(self.config.get("voice_enabled", True))
        self.tabs.tabBar().setTabVisible(self.memory_tab_index, not self.config.get("focus_mode", False))
        self.incognito_button.setVisible(not self.config.get("focus_mode", False))
        self.gaming_button.setVisible(not self.config.get("focus_mode", False))
        self.wake_button.setVisible(not self.config.get("focus_mode", False))
        self.proactive_check.setVisible(not self.config.get("focus_mode", False))
        self.interval_box.setVisible(not self.config.get("focus_mode", False))
        self.suggestion.setText(self._hotkey_hint())

    def _hotkey_hint(self):
        wake = self.config.get("wake_hotkey", DEFAULT_WAKE_HOTKEY)
        return "{} صوت  •  Alt+Shift+S سؤال صامت  •  Ctrl+Shift+P خصوصية".format(wake.upper())

    def persist(self):
        save_config(self.config)

    def change_theme(self, name):
        if name not in THEMES:
            return
        self.config["theme"] = name
        self.persist()
        self.apply_theme()

    def toggle_focus(self):
        self.config["focus_mode"] = not self.config.get("focus_mode", False)
        self.persist()
        self.apply_config_to_controls()

    def toggle_incognito(self):
        self.config["incognito"] = not self.config.get("incognito", False)
        self.persist()
        session_policy().sync_config(
            incognito=bool(self.config.get("incognito", False)),
            gaming=bool(self.config.get("gaming_mode", False)),
        )
        self.apply_config_to_controls()
        if hasattr(self, "agents_page") and self.tabs.currentIndex() == 4:
            self.agents_page.ensure_loaded()
        self.add_message("system", "تم تفعيل الجلسة الخاصة؛ لن تُحفظ رسائل هذه الجلسة في سجل المحادثات." if self.config["incognito"] else "انتهت الجلسة الخاصة.")

    def toggle_gaming(self):
        self.config["gaming_mode"] = not self.config.get("gaming_mode", False)
        self.persist()
        session_policy().sync_config(
            incognito=bool(self.config.get("incognito", False)),
            gaming=bool(self.config.get("gaming_mode", False)),
        )
        self.apply_config_to_controls()
        self.suggestion.setText("وضع الألعاب نشط: أُوقفت الفحوص الاستباقية والتنبيهات غير الضرورية." if self.config["gaming_mode"] else "وضع الألعاب متوقف.")
        self.update_proactive_timer()
        if self.config["gaming_mode"]:
            self.stop_wake_listener()
        elif self.config.get("wake_word_enabled"):
            self.start_wake_listener()

    def toggle_wake_word(self):
        self.config["wake_word_enabled"] = not self.config.get("wake_word_enabled", False)
        self.persist()
        self.apply_config_to_controls()
        if self.config["wake_word_enabled"]:
            self.start_wake_listener()
        else:
            self.stop_wake_listener()

    def set_voice_enabled(self, enabled):
        self.config["voice_enabled"] = enabled
        self.persist()

    def change_voice_language(self, index):
        value = self.voice_language.itemData(index)
        if value in ("ar-SA", "en-US"):
            self.config["voice_language"] = value
            self.persist()

    def toggle_proactive(self, enabled):
        if enabled and self.config.get("gaming_mode"):
            self.proactive_check.blockSignals(True)
            self.proactive_check.setChecked(False)
            self.proactive_check.blockSignals(False)
            return
        if enabled:
            answer = QMessageBox.warning(
                self, "تأكيد الفحص الاستباقي",
                "سيرسل LUNA لقطة مؤقتة من الشاشة إلى مزود الذكاء الاصطناعي كل "
                "{} ثانية لاقتراح مساعدة. لا تُحفظ اللقطة. هل تتابع؟".format(
                    self.config.get("proactive_interval", 60)
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.proactive_check.blockSignals(True)
                self.proactive_check.setChecked(False)
                self.proactive_check.blockSignals(False)
                return
        self.config["proactive_enabled"] = enabled
        self.persist()
        self.update_proactive_timer()

    def change_proactive_interval(self, value):
        if value in ("30", "60", "120"):
            self.config["proactive_interval"] = int(value)
            self.persist()
            self.update_proactive_timer()

    def update_proactive_timer(self):
        proactive_coordinator().configure(
            enabled=bool(self.config.get("proactive_enabled", False)),
            interval_s=int(self.config.get("proactive_interval", 60)),
        )
        if self.config.get("proactive_enabled") and not self.config.get("gaming_mode") and not TEST_MODE:
            self.timer.start(int(self.config.get("proactive_interval", 60)) * 1000)
        else:
            self.timer.stop()

    def set_status(self, text):
        self.status_label.setText("● " + text)
        self.island.setText("LUNA  •  " + text)
        if text != "جاهز":
            self.header.setStyleSheet("QFrame#header {{ border: 2px solid {}; border-radius: 16px; }}".format(THEMES[self.config["theme"]]["accent"]))
            if not TEST_MODE:
                self.edge_glow.activate(THEMES[self.config["theme"]]["accent"])
        else:
            self.header.setStyleSheet("")

    def add_message(self, role, text):
        label = {"user": "أنت", "assistant": "LUNA", "system": "النظام"}.get(role, role)
        safe = html.escape(text)
        safe = re.sub(
            r"\x60\x60\x60([^\n]*)\n(.*?)\x60\x60\x60",
            lambda match: '<pre style="white-space:pre-wrap;"><code>{}</code></pre>'.format(
                html.escape(match.group(2))
            ),
            safe,
            flags=re.DOTALL,
        )
        safe = re.sub(r"\x60([^\x60]+)\x60", r'<code style="direction:ltr;">\1</code>', safe)
        safe = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", safe)
        safe = safe.replace("\n", "<br>")

        def linkify(match):
            url = html.unescape(match.group(0)).rstrip(".,؟!")
            return '<a href="{0}">{1}</a>'.format(
                html.escape(url, quote=True), html.escape(url),
            )

        safe = re.sub(r"""https?://[^\s<>"']+""", linkify, safe)
        theme = THEMES[self.config["theme"]]
        if role == "user":
            bubble = FROST_TOKENS["color"]["accent_soft"]
            foreground = FROST_TOKENS["color"]["text_primary"]
            alignment = "left"
        elif role == "system":
            bubble = color_with_alpha(theme["card"], 205)
            foreground = theme["text"]
            alignment = "center"
        else:
            bubble = color_with_alpha(theme["card"], 246)
            foreground = theme["text"]
            alignment = "right"
        self.chat_view.append(
            '<table width="100%" cellspacing="0" cellpadding="0">'
            '<tr><td align="{align}">'
            '<table width="82%" cellspacing="0" cellpadding="0" bgcolor="{bubble}">'
            '<tr><td style="padding:15px 18px; color:{foreground}; '
            'border-radius:18px; direction:rtl; text-align:right;">'
            '<div style="font-size:11px; font-weight:700; margin-bottom:7px;">{label}</div>'
            '<div style="font-size:14px; line-height:1.65;">{body}</div>'
            '</td></tr></table></td></tr></table>'
            .format(
                align=alignment,
                bubble=bubble,
                foreground=foreground,
                label=html.escape(label),
                body=safe,
            )
        )
        if role in ("user", "assistant") and not self.config.get("incognito"):
            store_chat(role, text)

    def send_message(self):
        prompt = self.input.toPlainText().strip()
        if not prompt:
            return
        self.input.clear()
        if self.attachments:
            attached_text = []
            for path in self.attachments:
                try:
                    suffix = Path(path).suffix.lower()
                    if suffix in (".txt", ".md", ".csv", ".log", ".json", ".py", ".js", ".html"):
                        attached_text.append("الملف {}:\n{}".format(Path(path).name, Path(path).read_text(encoding="utf-8", errors="replace")[:12000]))
                    elif suffix in DocumentReader.SUPPORTED:
                        extracted = DocumentReader().read(path, max_chars=12000)
                        attached_text.append("محتوى الملف {}:\n{}".format(Path(path).name, extracted))
                    elif suffix in (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"):
                        extracted = _shared_ocr_reader().read(path)
                        attached_text.append("النص المستخرج من الصورة {}:\n{}".format(Path(path).name, extracted))
                except Exception as exc:
                    attached_text.append("تعذر قراءة الملف {}: {}".format(Path(path).name, exc))
            prompt = prompt + "\n\n" + "\n\n".join(attached_text)
            self.attachments.clear()
        self.last_user_prompt = prompt
        selected_mode = {0: "chat", 1: "agent", 2: "team", 3: "specialist"}.get(self.mode_box.currentIndex(), "chat")
        self.ask(prompt, mode=selected_mode, web=self.web_checkbox.isChecked())

    def attach_file(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "إرفاق ملفات",
            str(Path.home()),
            "Files (*.txt *.md *.csv *.log *.json *.py *.js *.html *.pdf *.docx *.xlsx *.pptx *.jpg *.jpeg *.png)",
        )
        if not paths:
            return
        self.attachments = list(paths)
        names = ", ".join(Path(path).name for path in paths)
        self.suggestion.setText("الملفات المرفقة: " + names)

    def copy_last_answer(self):
        if not getattr(self, "_last_answer", ""):
            QMessageBox.information(self, "نسخ الرد", "لا يوجد رد سابق للنسخ.")
            return
        QApplication.clipboard().setText(self._last_answer)
        self.suggestion.setText("نُسخ آخر رد إلى الحافظة.")

    def clear_chat_history(self):
        choice = QMessageBox.question(
            self, "مسح المحادثات",
            "هل تريد حذف سجل المحادثات المحفوظ على هذا الجهاز؟",
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        clear_chat_history()
        self.chat_view.clear()
        self.suggestion.setText("تم مسح سجل المحادثات.")

    def regenerate_last(self):
        prompt = getattr(self, "last_user_prompt", "")
        if not prompt:
            QMessageBox.information(self, "إعادة المحاولة", "لا توجد رسالة سابقة لإعادة إرسالها.")
            return
        selected_mode = {0: "chat", 1: "agent", 2: "team", 3: "specialist"}.get(self.mode_box.currentIndex(), "chat")
        self.ask(prompt, mode=selected_mode, web=self.web_checkbox.isChecked())

    def ask(self, prompt, mode="chat", image=None, web=False):
        if not prompt.strip():
            prompt = "اشرح ما يظهر في الصورة." if image else ""
        if not prompt:
            return
        self.add_message("user", prompt + (" [صورة شاشة]" if image else ""))
        worker = AssistantWorker(self.signals, self.config, prompt, mode, image, web)
        self.workers.add(worker)
        worker.start()
        threading.Thread(target=self._forget_worker, args=(worker,), daemon=True).start()

    def _forget_worker(self, worker):
        worker.join()
        self.workers.discard(worker)

    def on_completed(self, answer, mode):
        if mode == "proactive":
            self.proactive_running = False
            if self._proactive_key:
                proactive_coordinator().respond(self._proactive_key, True)
                self._proactive_key = None
            suggestion = answer.strip()
            if suggestion and suggestion.upper() != "NONE":
                self.suggestion.setText("اقتراح استباقي: " + suggestion)
            return
        self._last_answer = answer
        self.add_message("assistant", answer or "(لم يُرجع النموذج نصًا.)")
        if self.config.get("voice_enabled"):
            spoken = answer
            if self.config.get("gaming_mode"):
                spoken = answer.split("\n", 1)[0][:220]
            threading.Thread(
                target=VoiceOutput.speak,
                args=(spoken, self.config.get("cloud_tts_consent", False)),
                daemon=True,
            ).start()

    def on_failed(self, error, mode):
        if mode == "proactive":
            self.proactive_running = False
            if self._proactive_key:
                proactive_coordinator().respond(self._proactive_key, False)
                self._proactive_key = None
            self.suggestion.setText("تعذر الفحص الاستباقي: " + error)
            return
        self.set_status("تعذر إكمال الطلب")
        self.add_message("system", "تعذر إكمال الطلب: " + error)

    def confirm_tool(self, payload):
        if payload["name"] == "organize_downloads":
            files = list((Path.home() / "Downloads").glob("*"))
            count = sum(1 for path in files if path.is_file())
            summary = payload["summary"] + "\n\nعدد الملفات المرشحة: {}".format(count)
        else:
            summary = payload["summary"]
        box = QMessageBox(self)
        box.setWindowTitle("تأكيد إجراء الوكيل")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(summary)
        box.setInformativeText("لا تُدخل كلمات مرور. لا ينفذ LUNA هذا الإجراء دون موافقتك.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        payload["response"]["approved"] = box.exec() == QMessageBox.StandardButton.Yes
        payload["event"].set()

    def open_settings(self):
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            if values["api_key"]:
                save_api_key(values["provider"], values["api_key"])
            if not is_safe_wake_hotkey(values["wake_hotkey"]):
                QMessageBox.warning(
                    self, "اختصار غير صالح",
                    "استخدم مفتاحًا مع Ctrl وAlt أو Shift، وتجنب الاختصارات الشائعة.",
                )
                return
            self.config.update({
                key: values[key] for key in (
                    "provider", "model", "persona", "voice_enabled",
                    "wake_word_enabled", "voice_language", "wake_hotkey",
                    "stt_engine", "stt_model_path", "cloud_speech_consent",
                    "cloud_tts_consent", "incognito",
                    "gaming_mode", "proactive_enabled", "proactive_interval",
                    "mcp_server_enabled", "mcp_server_name", "mcp_server_command",
                    "mcp_server_args", "active_skill",
                )
            })
            self.persist()
            self.apply_config_to_controls()
            if not TEST_MODE:
                self.install_hotkeys()
            self.update_proactive_timer()
            if self.config["wake_word_enabled"] and not self.config["gaming_mode"]:
                self.start_wake_listener()
            else:
                self.stop_wake_listener()
            self.add_message("system", "حُفظت الإعدادات.")
        except Exception as exc:
            QMessageBox.critical(self, "تعذر حفظ الإعدادات", str(exc))

    def install_hotkeys(self):
        if keyboard is None:
            self.add_message("system", "الاختصارات العامة غير متاحة؛ مكتبة keyboard غير مثبتة.")
            return
        for handle in getattr(self, "_hotkey_handles", []):
            try:
                keyboard.remove_hotkey(handle)
            except Exception:
                pass
        self._hotkey_handles = []
        bindings = (
            (self.config.get("wake_hotkey", DEFAULT_WAKE_HOTKEY), self.hotkey_wake.emit),
            ("alt+shift+s", self.hotkey_silent.emit),
            ("ctrl+shift+p", self.hotkey_incognito.emit),
            ("ctrl+alt+h", self.hotkey_hover.emit),
        )
        for combination, callback in bindings:
            try:
                handle = keyboard.add_hotkey(combination, callback, suppress=False)
                self._hotkey_handles.append(handle)
            except Exception as exc:
                self.add_message(
                    "system",
                    "تعذر تثبيت الاختصار {}: {}".format(combination, exc),
                )

    def start_voice_capture(self):
        if (
            self.config.get("stt_engine") == "google"
            and not self.config.get("cloud_speech_consent", False)
        ):
            self.add_message("system", "التعرف السحابي مغلق؛ فعّل موافقة Google صراحةً من إعدادات الصوت.")
            return
        if sr is None or sd is None or np is None:
            self.add_message("system", "التعرف على الكلام غير متاح؛ ثبّت SpeechRecognition و sounddevice.")
            return
        self.set_status("يستمع…")
        threading.Thread(target=self._record_once, daemon=True).start()

    @staticmethod
    def record_audio(seconds):
        if sd is None or np is None or sr is None:
            raise RuntimeError("مكتبات الميكروفون غير مثبتة.")
        samples = sd.rec(
            int(seconds * 16000), samplerate=16000, channels=1, dtype="int16",
        )
        sd.wait()
        audio = sr.AudioData(samples.tobytes(), 16000, 2)
        volume = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
        return audio, volume

    def _transcribe_audio(self, audio):
        engine = self.config.get("stt_engine", "vosk")
        language = self.config.get("voice_language", "ar-SA")
        if engine == "google":
            if not self.config.get("cloud_speech_consent", False):
                raise RuntimeError(
                    "لم تتم الموافقة على إرسال الصوت. فعّل موافقة Google من إعدادات الصوت أولًا."
                )
            if self.recognizer is None:
                raise RuntimeError("محرك Google يحتاج SpeechRecognition.")
            # Selecting Google in settings is the explicit consent to send audio externally.
            return self.recognizer.recognize_google(audio, language=language)
        if engine not in {"vosk", "faster-whisper"}:
            raise RuntimeError("محرك التعرف على الصوت غير معروف.")
        from luna_integrations.speech import LocalWhisperSTT, VoskSTT
        model_directory = Path(
            self.config.get("stt_model_path") or (CONFIG_DIR / "models" / "vosk-ar")
        ).expanduser()
        cache_key = (engine, str(model_directory), language)
        if self._local_stt is None or self._local_stt_key != cache_key:
            if engine == "vosk":
                self._local_stt = VoskSTT(model_directory)
            else:
                self._local_stt = LocalWhisperSTT(
                    model_directory, language=language.split("-", 1)[0]
                )
            self._local_stt_key = cache_key
        wav_data = audio.get_wav_data(convert_rate=16000, convert_width=2)
        filename = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
                filename = handle.name
                handle.write(wav_data)
            result = self._local_stt.transcribe(filename)
            if not result.strip():
                raise RuntimeError("لم يتم التعرف على كلام واضح.")
            return result.strip()
        finally:
            if filename and os.path.exists(filename):
                try:
                    os.unlink(filename)
                except OSError:
                    pass

    def _record_once(self):
        try:
            audio, _ = self.record_audio(7)
            text = self._transcribe_audio(audio)
            self.signals.wake.emit("SEND:" + text)
        except Exception as exc:
            self.signals.wake.emit("ERROR:" + str(exc))

    def start_wake_listener(self):
        if self.config.get("gaming_mode"):
            return
        if (
            self.config.get("stt_engine") == "google"
            and not self.config.get("cloud_speech_consent", False)
        ):
            self.add_message("system", "كلمة التنبيه السحابية تحتاج موافقة Google الصريحة من إعدادات الصوت.")
            return
        if self.voice_listener is not None:
            return
        if sr is None or self.recognizer is None or sd is None or np is None:
            if sr is None or sd is None:
                self.add_message("system", "كلمة التنبيه تحتاج SpeechRecognition و sounddevice وميكروفونًا صالحًا.")
            return
        try:
            if not sd.query_devices(kind="input"):
                raise RuntimeError("لا يوجد جهاز إدخال صوت افتراضي.")
        except Exception as exc:
            self.add_message("system", "تعذر الوصول إلى الميكروفون: " + str(exc))
            return
        self.wake_stop.clear()
        self.voice_listener = threading.Thread(target=self._wake_loop, daemon=True)
        self.voice_listener.start()
        if self.config.get("stt_engine", "vosk") == "google":
            detail = "سيُرسل الصوت إلى Google للتعرف عليه لأنك اخترت المحرك السحابي."
        else:
            detail = "سيُعالج الصوت محليًا على جهازك؛ لا يُرسل إلى خدمة التعرف على الكلام."
        self.add_message("system", "بدأ الاستماع لكلمة LUNA / لونا. " + detail)

    def _wake_loop(self):
        while not self.wake_stop.is_set():
            try:
                audio, volume = self.record_audio(3)
                if volume < 250:
                    continue
                text = self._transcribe_audio(audio)
                if re.search(r"\bLUNA\b|لونا", text, re.IGNORECASE):
                    self.signals.wake.emit("WAKE:" + text)
            except Exception as exc:
                if self.wake_stop.is_set():
                    break
                self.signals.wake.emit("ERROR:" + str(exc))
                self.wake_stop.set()
                break

    def stop_wake_listener(self):
        if self.voice_listener is not None:
            self.wake_stop.set()
            self.voice_listener = None

    def on_wake_text(self, message):
        if message.startswith("ERROR:"):
            self.set_status("جاهز")
            self.add_message("system", "تعذر التعرف على الصوت: " + message[6:])
        elif message.startswith("SEND:"):
            text = message[5:].strip()
            if text:
                self.ask(text)
        elif message.startswith("WAKE:"):
            spoken = re.sub(r"\bLUNA\b|لونا", "", message[5:], flags=re.IGNORECASE).strip(" ,.!؟")
            if spoken:
                self.ask(spoken)
            else:
                self.start_voice_capture()

    def open_silent_ask(self):
        dialog = SilentAskDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        prompt = dialog.prompt.toPlainText().strip()
        mode = dialog.mode.currentIndex()
        if mode == 0:
            self.ask(prompt or "مرحبًا")
        elif mode == 1:
            self.ask(prompt or "حلّل الشاشة الحالية وأجب عن السؤال.", image=capture_screen())
        elif mode == 2:
            self.ask(prompt or "نفّذ المهمة المطلوبة بأمان.", mode="agent")
        else:
            self.begin_region_capture(prompt)

    def begin_region_capture(self, prompt):
        try:
            image = capture_screen()
            self.region_selector = RegionSelector(image)
            self.region_selector.selected.connect(lambda crop: self.ask(prompt or "اشرح المنطقة المحددة.", image=crop))
            self.region_selector.cancelled.connect(lambda: self.set_status("جاهز"))
        except Exception as exc:
            self.add_message("system", "تعذر قص الشاشة: " + str(exc))

    def hover_to_ask(self):
        try:
            if mss is None:
                raise RuntimeError("مكتبة mss غير مثبتة.")
            point = QCursor.pos()
            screen = QGuiApplication.screenAt(point)
            if screen is None:
                raise RuntimeError("تعذر تحديد الشاشة أسفل المؤشر.")
            scale = screen.devicePixelRatio()
            x, y = int(point.x() * scale), int(point.y() * scale)
            width, height = int(640 * scale), int(360 * scale)
            image = capture_screen({"left": max(0, x - width // 2), "top": max(0, y - height // 2), "width": width, "height": height})
            self.ask("اشرح أو ترجم العنصر الموجود تحت مؤشر الماوس.", image=image)
        except Exception as exc:
            self.add_message("system", "تعذر فحص موضع المؤشر: " + str(exc))

    def perform_proactive_check(self):
        if self.proactive_running or self.config.get("gaming_mode") or self.config.get("incognito"):
            return
        suggestion = proactive_coordinator().tick()
        if suggestion is None or suggestion.action_type != "screen_check":
            return
        try:
            image = capture_screen()
        except Exception as exc:
            self.suggestion.setText("تعذر فحص الشاشة: " + str(exc))
            proactive_coordinator().respond(suggestion.key, False)
            return
        worker = AssistantWorker(
            self.signals, self.config,
            "افحص الشاشة واقترح مساعدة عملية واحدة فقط إن وجدت. إذا لم توجد حاجة واضحة، أجب بكلمة NONE.",
            mode="proactive", image=image,
        )
        self.proactive_running = True
        self._proactive_key = suggestion.key
        def finish():
            worker.join()
            self.workers.discard(worker)
        self.workers.add(worker)
        worker.start()
        threading.Thread(target=finish, daemon=True).start()

    def paintEvent(self, event):
        theme = THEMES[self.config["theme"]]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, QColor(FROST_TOKENS["color"]["bg_top_left"]))
        gradient.setColorAt(0.52, QColor(FROST_TOKENS["color"]["bg_mid"]))
        gradient.setColorAt(1.0, QColor(FROST_TOKENS["color"]["bg_deep"]))
        painter.fillRect(self.rect(), gradient)

        glow = QRadialGradient(self.width() * 0.82, self.height() * 0.96, max(120, self.width() * 0.34))
        glow.setColorAt(0.0, QColor(63, 143, 234, 60))
        glow.setColorAt(0.55, QColor(102, 179, 244, 24))
        glow.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRect(0, 0, self.width(), self.height()))

        painter.setPen(QPen(QColor(255, 255, 255, 190), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for offset in (0.18, 0.56):
            path = QPainterPath()
            start_y = int(self.height() * offset)
            path.moveTo(-80, start_y)
            path.cubicTo(self.width() * 0.22, start_y - 180,
                         self.width() * 0.72, start_y + 220,
                         self.width() + 100, start_y - 20)
            painter.drawPath(path)

        accent = QColor(theme["accent"])
        accent.setAlpha(18)
        painter.setPen(QPen(accent, 10))
        painter.drawArc(QRect(-220, -180, self.width() * 2, self.height() + 360),
                        20 * 16, 110 * 16)
        super().paintEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        self.stop_wake_listener()
        if keyboard is not None and not TEST_MODE:
            try:
                keyboard.unhook_all()
            except Exception:
                pass
        try:
            _BROWSER_ENGINE.close()
        finally:
            _RESOURCE_MANAGER.release_all()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    font = QFont("Segoe UI")
    font.setPointSize(10)
    app.setFont(font)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    app.setProperty("luna_language", "ar")
    try:
        window = LunaWindow(app)
        window.show()
        if TEST_MODE:
            QTimer.singleShot(3000, app.quit)
        return app.exec()
    except Exception as exc:
        if TEST_MODE:
            print("LUNA startup error:", repr(exc), file=sys.stderr)
        else:
            QMessageBox.critical(None, "تعذر تشغيل LUNA", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
