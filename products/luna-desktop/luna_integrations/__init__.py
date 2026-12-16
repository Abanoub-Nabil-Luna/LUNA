"""Optional, permission-aware integrations for LUNA Desktop."""
from .permissions import PermissionManager, PermissionLevel, PermissionRequired
from .documents import DocumentReader, DocumentReadError
from .windows import WindowsController, IntegrationUnavailable
from .ocr import OCRReader, OCRUnavailable
from .speech import LocalWhisperSTT, VoskSTT, WakeWordDetector, SpeechUnavailable
from .selenium_browser import SeleniumBrowser
from .mcp_client import MCPConnector, MCPServerConfig
from .mcp_manager import MCPServerRegistry
from .mcp_agent import MCPAgentBridge
from .browser_engine import BrowserEngine
from .voice_engine import VoiceEngine
from .resource_manager import ResourceManager, ResourceSnapshot
from .extensions import ExtensionManager, ExtensionError
from .plugin_runtime import WasmPluginRuntime, PluginRuntimeError, PluginRuntimeUnavailable
from .plugin_signatures import SigstorePluginVerifier, PluginSignatureError

__all__ = [
    "PermissionManager", "PermissionLevel", "PermissionRequired",
    "DocumentReader", "DocumentReadError",
    "WindowsController", "IntegrationUnavailable",
    "OCRReader", "OCRUnavailable", "LocalWhisperSTT", "VoskSTT", "WakeWordDetector", "SpeechUnavailable",
    "SeleniumBrowser", "MCPConnector", "MCPServerConfig", "MCPServerRegistry", "MCPAgentBridge",
    "BrowserEngine", "VoiceEngine", "ResourceManager", "ResourceSnapshot",
    "ExtensionManager", "ExtensionError", "WasmPluginRuntime", "PluginRuntimeError",
    "PluginRuntimeUnavailable", "SigstorePluginVerifier", "PluginSignatureError",
]
