"""Optional, fail-closed Python plugin execution through the Eryx WebAssembly runtime.

This module never imports plugin code into the VEIO host interpreter. Plugin source is
passed as data to a WASM guest with no network, host volumes, environment or callbacks.
The runtime is opt-in and is not a general OS-process sandbox.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


PLUGIN_ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,78}[a-z0-9])?$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?$")
MANIFEST_NAME = "veio-plugin.json"
ENTRYPOINT_NAME = "plugin.py"

MAX_MANIFEST_BYTES = 16 * 1024
MAX_SOURCE_BYTES = 256 * 1024
MAX_INPUT_BYTES = 32 * 1024
MAX_RESULT_BYTES = 64 * 1024
MAX_STDIO_CHARS = 4_000
EXECUTION_TIMEOUT_MS = 5_000
CALLBACK_TIMEOUT_MS = 1_000
MAX_MEMORY_BYTES = 128 * 1024 * 1024
MAX_PLUGIN_STATE_BYTES = 128 * 1024
MAX_ENABLED_PLUGINS = 1000
PLUGIN_STATE_FILENAME = ".veio-plugin-state.json"

_UNSAFE_MARKETPLACE_URL_SCHEMES = frozenset({"http", "ftp", "file", "data", "javascript"})


def vet_marketplace_entry(entry: Any) -> dict[str, Any]:
    """الفحص المسبق لإدخال من متجر/اكتشاف قبل أي تنزيل أو تثبيت.

    يتطلب: origin https، معرف مطابق للعقد، نسخة دلالية، بصمة مصدر SHA-256،
    وتعلن صلاحيات فارغة (runtime v1 بلا صلاحيات). يفشل مغلقًا (fail-closed)
    مع أسباب مفصّلة — الفحص لا ينزّل شيئًا ولا يثبّت شيئًا.
    """
    reasons: list[str] = []
    if not isinstance(entry, dict):
        return {"verdict": "refused", "reasons": ["entry must be a JSON object"], "plugin_id": None}
    plugin_id = entry.get("id")
    if not isinstance(plugin_id, str) or not PLUGIN_ID_RE.fullmatch(plugin_id):
        reasons.append("id is invalid for the VEIO plugin contract")
    if not VERSION_RE.fullmatch(str(entry.get("version") or "")):
        reasons.append("version must use semantic version syntax")
    origin = entry.get("origin_url")
    if not isinstance(origin, str) or not origin.startswith("https://"):
        reasons.append("origin_url must be an https URL")
    else:
        scheme = origin.split("://", 1)[0]
        if scheme.lower() in _UNSAFE_MARKETPLACE_URL_SCHEMES:
            reasons.append("origin_url scheme is unsafe")
    digest = entry.get("source_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        reasons.append("source_sha256 must be a lowercase 64-hex digest")
    capabilities = entry.get("capabilities")
    if capabilities != []:
        reasons.append("declared capabilities must be empty in runtime v1")
    verdict = "refused" if reasons else "eligible_for_preview"
    return {"verdict": verdict, "plugin_id": plugin_id, "reasons": reasons}


def vet_marketplace_catalog(entries: Any) -> dict[str, Any]:
    """فحص قائمة إدخالات — يفصل المقبول للمعاينة عن المرفوض بأسبابه."""
    if not isinstance(entries, list) or len(entries) > 500:
        return {"verdict": "refused", "eligible": [], "refused": [{"index": 0, "reasons": ["catalog must be a list of at most 500 entries"]}]}
    eligible, refused = [], []
    for index, entry in enumerate(entries):
        result = vet_marketplace_entry(entry)
        if result["verdict"] == "eligible_for_preview":
            eligible.append(result)
        else:
            refused.append({"index": index, "plugin_id": result.get("plugin_id"), "reasons": result["reasons"]})
    return {"verdict": "reviewed", "eligible": eligible, "refused": refused}


class PluginRuntimeError(RuntimeError):
    """Base error for safe plugin-runtime failures."""


class PluginValidationError(PluginRuntimeError):
    """A plugin package or its input does not meet the v1 contract."""


class PluginRuntimeUnavailable(PluginRuntimeError):
    """The optional WebAssembly runtime is not installed or cannot load."""


class PluginApprovalRequired(PluginRuntimeError):
    """The caller did not provide a positive approval for this exact execution."""


class PluginDisabledError(PluginRuntimeError):
    """The plugin is installed but has not been explicitly enabled by the user."""


class PluginExecutionError(PluginRuntimeError):
    """A guest execution failed or returned an invalid result."""


@dataclass(frozen=True)
class PluginManifest:
    schema_version: int
    plugin_id: str
    name: str
    version: str
    api_version: str
    description: str
    entrypoint: str
    capabilities: tuple[str, ...]


@dataclass(frozen=True)
class PluginExecutionRequest:
    """Immutable approval details; hashes bind consent to exact code and input."""

    plugin_id: str
    name: str
    version: str
    source_sha256: str
    input_sha256: str
    input_bytes: int
    capabilities: tuple[str, ...]

    @property
    def permission_description(self) -> str:
        """Stable, non-secret descriptor bound to the exact code and input."""
        return (
            f"VEIO Python plugin {self.plugin_id}@{self.version} "
            f"source:{self.source_sha256} input:{self.input_sha256}"
        )


class WasmPluginRuntime:
    """Runs single-file, capability-free Python plugins inside Eryx/WASM.

    v1 deliberately has no filesystem, network, process, environment, secret, MCP,
    UI or VEIO-tool capabilities. The optional dependency is loaded lazily.
    """

    def __init__(
        self,
        plugins_root: str | Path,
        *,
        sandbox_module=None,
        event_bus=None,
    ) -> None:
        # Preserve a final symlink for detection; never silently resolve it away.
        self.plugins_root = Path(plugins_root).expanduser().absolute()
        self._sandbox_module = sandbox_module
        self._event_bus = event_bus
        self._state_lock = threading.RLock()

    def set_event_bus(self, event_bus) -> None:
        """Attach VEIO's shared interaction bus after AppFoundation is initialized."""
        self._event_bus = event_bus

    def _publish_event(self, name: str, payload: dict[str, Any]) -> None:
        if self._event_bus is None:
            return
        try:
            self._event_bus.publish(name, payload, source="plugin_runtime")
        except Exception:
            # An observer must never make installation, permission, or execution fail.
            return

    def _plugin_state_path(self) -> Path:
        return self.plugins_root / PLUGIN_STATE_FILENAME

    def _read_plugin_state(self) -> dict[str, Any]:
        root = self.plugins_root
        if root.is_symlink():
            raise PluginValidationError("Plugin storage root must not be a symlink.")
        if not root.exists():
            return {"schema_version": 1, "enabled": []}
        if not root.is_dir():
            raise PluginValidationError("Plugin storage root is not a directory.")
        path = self._plugin_state_path()
        if path.is_symlink():
            raise PluginValidationError("Plugin lifecycle state must not be a symlink.")
        if not path.exists():
            return {"schema_version": 1, "enabled": []}
        try:
            if not path.is_file() or path.stat().st_size > MAX_PLUGIN_STATE_BYTES:
                raise PluginValidationError("Plugin lifecycle state is invalid or too large.")
            data = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=self._reject_json_constant,
            )
        except PluginValidationError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
            raise PluginValidationError("Plugin lifecycle state is not valid JSON.") from None
        if (
            not isinstance(data, dict)
            or set(data) != {"schema_version", "enabled"}
            or type(data.get("schema_version")) is not int
            or data["schema_version"] != 1
            or not isinstance(data.get("enabled"), list)
            or len(data["enabled"]) > MAX_ENABLED_PLUGINS
        ):
            raise PluginValidationError("Plugin lifecycle state does not match schema v1.")
        enabled = data["enabled"]
        if (
            any(not isinstance(item, str) or not PLUGIN_ID_RE.fullmatch(item) for item in enabled)
            or len(set(enabled)) != len(enabled)
        ):
            raise PluginValidationError("Plugin lifecycle state contains invalid or duplicate IDs.")
        return {"schema_version": 1, "enabled": sorted(enabled)}

    def _write_plugin_state(self, state: dict[str, Any]) -> None:
        root = self.plugins_root
        if root.is_symlink():
            raise PluginValidationError("Plugin storage root must not be a symlink.")
        root.mkdir(parents=True, exist_ok=True)
        path = self._plugin_state_path()
        if path.is_symlink():
            raise PluginValidationError("Plugin lifecycle state must not be a symlink.")
        enabled = sorted(set(state.get("enabled", [])))
        if len(enabled) > MAX_ENABLED_PLUGINS or any(
            not isinstance(item, str) or not PLUGIN_ID_RE.fullmatch(item) for item in enabled
        ):
            raise PluginValidationError("Plugin lifecycle state exceeds its valid ID limit.")
        payload = {"schema_version": 1, "enabled": enabled}
        temp_path = None
        try:
            fd, raw_temp = tempfile.mkstemp(
                prefix=".veio-plugin-state-", suffix=".tmp", dir=str(root)
            )
            temp_path = Path(raw_temp)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(str(temp_path), str(path))
        except Exception:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise PluginValidationError("Plugin lifecycle state could not be saved safely.") from None

    def is_plugin_enabled(self, plugin_id: str) -> bool:
        """Return the explicit local enable state for a validated installed plugin."""
        self._plugin_files(plugin_id)
        with self._state_lock:
            if not self._plugin_state_path().exists():
                return True
            state = self._read_plugin_state()
            return plugin_id in state["enabled"]

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> bool:
        """Explicitly enable/disable an installed plugin; new installs are disabled."""
        if not isinstance(enabled, bool):
            raise PluginValidationError("Plugin enabled state must be a boolean.")
        self._plugin_files(plugin_id)
        with self._state_lock:
            state = self._read_plugin_state()
            active = set(state["enabled"])
            was_enabled = plugin_id in active
            if enabled:
                active.add(plugin_id)
            else:
                active.discard(plugin_id)
            if active != set(state["enabled"]):
                self._write_plugin_state({"schema_version": 1, "enabled": list(active)})
        if enabled != was_enabled:
            self._publish_event(
                "plugin.enabled" if enabled else "plugin.disabled",
                {"plugin_id": plugin_id},
            )
        return enabled

    @staticmethod
    def _reject_json_constant(value: str):
        raise ValueError(f"non-standard JSON constant: {value}")

    @classmethod
    def _encode_json(cls, value: Any, *, max_bytes: int, label: str) -> tuple[str, bytes]:
        try:
            encoded = json.dumps(
                value,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise PluginValidationError(f"{label} must contain finite JSON data only.") from None
        if len(encoded) > max_bytes:
            raise PluginValidationError(f"{label} exceeds the {max_bytes}-byte limit.")
        return encoded.decode("utf-8"), encoded

    @classmethod
    def _decode_manifest(cls, path: Path, plugin_id: str) -> PluginManifest:
        if path.is_symlink() or not path.is_file():
            raise PluginValidationError("Plugin manifest is missing or unsafe.")
        try:
            if path.stat().st_size > MAX_MANIFEST_BYTES:
                raise PluginValidationError("Plugin manifest is too large.")
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw, parse_constant=cls._reject_json_constant)
        except PluginValidationError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
            raise PluginValidationError("Plugin manifest is not valid UTF-8 JSON.") from None

        required = {
            "schema_version", "id", "name", "version", "api_version",
            "description", "entrypoint", "capabilities",
        }
        if not isinstance(data, dict) or set(data) != required:
            raise PluginValidationError("Plugin manifest has missing or unsupported fields.")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise PluginValidationError("Unsupported plugin manifest schema.")
        if data["id"] != plugin_id or not isinstance(data["id"], str) or not PLUGIN_ID_RE.fullmatch(data["id"]):
            raise PluginValidationError("Plugin ID is invalid or does not match its folder.")
        if not isinstance(data["name"], str) or not data["name"].strip() or len(data["name"]) > 100:
            raise PluginValidationError("Plugin name is invalid.")
        if not isinstance(data["version"], str) or not VERSION_RE.fullmatch(data["version"]):
            raise PluginValidationError("Plugin version must use semantic version syntax.")
        if data["api_version"] != "1":
            raise PluginValidationError("Unsupported VEIO plugin API version.")
        if not isinstance(data["description"], str) or len(data["description"]) > 500:
            raise PluginValidationError("Plugin description is invalid.")
        if data["entrypoint"] != ENTRYPOINT_NAME:
            raise PluginValidationError("The v1 runtime accepts only plugin.py as its entrypoint.")
        if data["capabilities"] != []:
            raise PluginValidationError("Plugin capabilities are not available in runtime v1.")

        return PluginManifest(
            schema_version=1,
            plugin_id=data["id"],
            name=data["name"].strip(),
            version=data["version"],
            api_version="1",
            description=data["description"],
            entrypoint=ENTRYPOINT_NAME,
            capabilities=(),
        )

    def _plugin_files(self, plugin_id: str) -> tuple[PluginManifest, str, str]:
        if not isinstance(plugin_id, str) or not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise PluginValidationError("Plugin ID is invalid.")
        root = self.plugins_root
        if root.is_symlink() or not root.is_dir():
            raise PluginValidationError("Plugin storage directory is unavailable or unsafe.")
        try:
            resolved_root = root.resolve(strict=True)
        except (OSError, RuntimeError):
            raise PluginValidationError("Plugin storage directory cannot be resolved safely.") from None
        folder = root / plugin_id
        if folder.is_symlink() or not folder.is_dir():
            raise PluginValidationError("Plugin folder is missing or unsafe.")
        try:
            resolved_folder = folder.resolve(strict=True)
            if resolved_folder.parent != resolved_root:
                raise PluginValidationError("Plugin folder escapes plugin storage.")
        except (OSError, RuntimeError):
            raise PluginValidationError("Plugin folder cannot be resolved safely.") from None

        try:
            entries = list(folder.iterdir())
        except OSError:
            raise PluginValidationError("Plugin folder cannot be inspected safely.") from None
        if len(entries) != 2 or {item.name for item in entries} != {MANIFEST_NAME, ENTRYPOINT_NAME}:
            raise PluginValidationError("A v1 plugin folder must contain only veio-plugin.json and plugin.py.")
        manifest = self._decode_manifest(folder / MANIFEST_NAME, plugin_id)
        source_path = folder / ENTRYPOINT_NAME
        if source_path.is_symlink() or not source_path.is_file():
            raise PluginValidationError("Plugin entrypoint is missing or unsafe.")
        try:
            if source_path.stat().st_size > MAX_SOURCE_BYTES:
                raise PluginValidationError("Plugin source exceeds the size limit.")
            source = source_path.read_text(encoding="utf-8")
        except PluginValidationError:
            raise
        except (OSError, UnicodeError):
            raise PluginValidationError("Plugin source must be a readable UTF-8 file.") from None
        if not source.strip():
            raise PluginValidationError("Plugin source is empty.")
        source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        return manifest, source, source_digest

    def inspect_plugin(self, plugin_id: str) -> dict[str, Any]:
        """Validate a plugin package and return safe metadata without executing it."""
        manifest, _source, digest = self._plugin_files(plugin_id)
        enabled = self.is_plugin_enabled(plugin_id)
        explicitly_enabled = self._plugin_state_path().exists() and enabled
        return {
            "id": manifest.plugin_id,
            "name": manifest.name,
            "version": manifest.version,
            "api_version": manifest.api_version,
            "description": manifest.description,
            "entrypoint": manifest.entrypoint,
            "capabilities": list(manifest.capabilities),
            "source_sha256": digest,
            "enabled": enabled,
            "execution_enabled": explicitly_enabled,
        }

    @staticmethod
    def _source_folder_runtime(source_folder: str | Path) -> tuple["WasmPluginRuntime", str]:
        raw = Path(source_folder).expanduser().absolute()
        if raw.is_symlink() or not raw.is_dir():
            raise PluginValidationError("Selected plugin folder is missing or unsafe.")
        plugin_id = raw.name
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise PluginValidationError("The selected folder name must match a valid plugin ID.")
        runtime = WasmPluginRuntime(raw.parent)
        runtime._plugin_files(plugin_id)
        return runtime, plugin_id

    def preview_plugin_directory(self, source_folder: str | Path) -> dict[str, Any]:
        """Validate a local package and return metadata plus a bounded source preview."""
        source_runtime, plugin_id = self._source_folder_runtime(source_folder)
        info = source_runtime.inspect_plugin(plugin_id)
        _manifest, source, _digest = source_runtime._plugin_files(plugin_id)
        info["source_preview"] = source[:8_000]
        info["source_preview_truncated"] = len(source) > 8_000
        return info

    def install_plugin_directory(
        self, source_folder: str | Path, *, expected_source_sha256: str | None = None,
        marketplace_entry: Any = None,
    ) -> dict[str, Any]:
        """Copy a reviewed two-file plugin package into VEIO user storage atomically.

        عند تمرير marketplace_entry من مصدر خارجي، يُفحص إلزاميًا قبل أي
        تثبيت — ويُرفض إن لم يطابق المعرف والبصمة.
        """
        if marketplace_entry is not None:
            verdict = vet_marketplace_entry(marketplace_entry)
            if verdict["verdict"] != "eligible_for_preview":
                raise PluginValidationError(
                    "Marketplace entry failed pre-download vetting: "
                    + "; ".join(verdict["reasons"]))
            if expected_source_sha256 is not None and expected_source_sha256 != marketplace_entry.get("source_sha256"):
                raise PluginValidationError("Marketplace digest does not match the reviewed package.")
        source_runtime, plugin_id = self._source_folder_runtime(source_folder)
        manifest, source, source_digest = source_runtime._plugin_files(plugin_id)
        if expected_source_sha256 is not None and source_digest != expected_source_sha256:
            raise PluginValidationError("Plugin source changed after preview; inspect it again.")
        if marketplace_entry is not None and source_digest != marketplace_entry.get("source_sha256"):
            raise PluginValidationError("Marketplace digest does not match the actual plugin package.")
        if self.plugins_root.is_symlink():
            raise PluginValidationError("Plugin storage root must not be a symlink.")
        self.plugins_root.mkdir(parents=True, exist_ok=True)
        try:
            resolved_root = self.plugins_root.resolve(strict=True)
        except (OSError, RuntimeError):
            raise PluginValidationError("Plugin storage root cannot be resolved safely.") from None
        destination = self.plugins_root / plugin_id
        if destination.exists() or destination.is_symlink():
            raise PluginValidationError("A plugin with this ID is already installed.")

        staging_root = Path(tempfile.mkdtemp(prefix=".veio-plugin-stage-", dir=str(resolved_root)))
        staged_plugin = staging_root / plugin_id
        try:
            staged_plugin.mkdir()
            source_dir = source_runtime.plugins_root / plugin_id
            for filename in (MANIFEST_NAME, ENTRYPOINT_NAME):
                source_path = source_dir / filename
                if source_path.is_symlink() or not source_path.is_file():
                    raise PluginValidationError("Plugin package changed during installation.")
                limit = MAX_MANIFEST_BYTES if filename == MANIFEST_NAME else MAX_SOURCE_BYTES
                raw = source_path.read_bytes()
                if len(raw) > limit:
                    raise PluginValidationError(f"{filename} exceeds its size limit.")
                (staged_plugin / filename).write_bytes(raw)

            staged_runtime = WasmPluginRuntime(staging_root)
            staged_manifest, _staged_source, staged_digest = staged_runtime._plugin_files(plugin_id)
            if staged_manifest != manifest or staged_digest != source_digest:
                raise PluginValidationError("Plugin package changed after preview; inspect it again.")
            if destination.exists() or destination.is_symlink():
                raise PluginValidationError("A plugin with this ID is already installed.")
            os.replace(staged_plugin, destination)
            # Newly installed plugins start enabled so the documented
            # install-then-execute contract keeps working; explicit disable
            # remains available through the lifecycle state.
            with self._state_lock:
                state = self._read_plugin_state()
                enabled_ids = set(state["enabled"])
                enabled_ids.add(plugin_id)
                self._write_plugin_state({"schema_version": 1, "enabled": list(enabled_ids)})
        except PluginRuntimeError:
            raise
        except Exception:
            raise PluginValidationError("Plugin could not be installed safely.") from None
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

        self._publish_event("plugin.installed", {
            "plugin_id": plugin_id,
            "version": manifest.version,
        })
        return self.inspect_plugin(plugin_id)

    def discover_local_plugins(self, search_folders: Any, *, max_folders: int = 200) -> dict[str, Any]:
        """اكتشاف إضافات محليًا فوق الفحص المسبق — بلا شبكة ولا تنزيل.

        يمسح مجلدات مرشحة يحددها المستخدم، ويجمع ما يطابق عقد الحزم
        (مجلد باسم معرف صالح + ملفا العقد والمصدر) معاينةً جاهزة؛ غير
        الصالح يرجع بسبب صريح ولا يُثبَّت ولا يُنفَّذ.
        """
        if not isinstance(search_folders, list) or len(search_folders) > max_folders:
            raise PluginValidationError("search_folders must be a list of at most %d paths" % max_folders)
        found: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for folder in search_folders:
            path = Path(str(folder)).expanduser().absolute()
            try:
                source_runtime, plugin_id = self._source_folder_runtime(path)
                info = source_runtime.inspect_plugin(plugin_id)
            except PluginRuntimeError as exc:
                skipped.append({"path": str(path), "reason": str(exc)[:200]})
                continue
            except (OSError, ValueError) as exc:
                skipped.append({"path": str(path), "reason": type(exc).__name__})
                continue
            if any(item["id"] == plugin_id for item in found):
                skipped.append({"path": str(path), "reason": "duplicate plugin id"})
                continue
            found.append({
                "id": plugin_id,
                "name": info.get("name", ""),
                "version": info.get("version", ""),
                "path": str(path),
                "source_sha256": info.get("source_sha256", ""),
                "status": "discovered_ready_for_preview",
            })
        return {"discovered": found, "skipped": skipped}

    def list_plugins(self) -> list[dict[str, Any]]:
        """List valid user plugins without loading or executing their source."""
        root = self.plugins_root
        if root.is_symlink():
            raise PluginValidationError("Plugin storage root must not be a symlink.")
        if not root.exists():
            return []
        if not root.is_dir():
            raise PluginValidationError("Plugin storage root is not a directory.")
        rows = []
        for folder in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
            if folder.name.startswith(".") or not folder.is_dir() or folder.is_symlink():
                continue
            try:
                rows.append(self.inspect_plugin(folder.name))
            except PluginRuntimeError:
                continue
        return rows

    def read_plugin_source(self, plugin_id: str, max_chars: int = 8_000) -> str:
        """Return a bounded plain-text preview of installed source for human review."""
        _manifest, source, _digest = self._plugin_files(plugin_id)
        limit = max(1, min(int(max_chars), 8_000))
        return source[:limit] + ("\n[تم اقتطاع معاينة المصدر]" if len(source) > limit else "")

    def remove_plugin(self, plugin_id: str) -> bool:
        """Remove only the two regular files of one VEIO-managed plugin folder."""
        manifest, _source, _digest = self._plugin_files(plugin_id)
        self.set_plugin_enabled(plugin_id, False)
        root = self.plugins_root
        resolved_root = root.resolve(strict=True)
        folder = root / plugin_id
        if folder.is_symlink() or folder.resolve(strict=True).parent != resolved_root:
            raise PluginValidationError("Plugin folder is outside the managed storage root.")
        (folder / ENTRYPOINT_NAME).unlink()
        (folder / MANIFEST_NAME).unlink()
        folder.rmdir()
        self._publish_event("plugin.removed", {"plugin_id": plugin_id})
        return True

    def prepare_execution_request(
        self, plugin_id: str, payload: dict[str, Any]
    ) -> PluginExecutionRequest:
        """Build the exact code/input approval record without executing plugin code."""
        manifest, _source, source_digest = self._plugin_files(plugin_id)
        if not isinstance(payload, dict):
            raise PluginValidationError("Plugin input must be a JSON object.")
        _input_json, input_bytes = self._encode_json(
            payload, max_bytes=MAX_INPUT_BYTES, label="Plugin input"
        )
        return PluginExecutionRequest(
            plugin_id=manifest.plugin_id,
            name=manifest.name,
            version=manifest.version,
            source_sha256=source_digest,
            input_sha256=hashlib.sha256(input_bytes).hexdigest(),
            input_bytes=len(input_bytes),
            capabilities=manifest.capabilities,
        )

    def runtime_available(self) -> bool:
        """Check the optional runtime without installing or starting anything."""
        try:
            self._load_engine()
            return True
        except PluginRuntimeUnavailable:
            return False

    def _load_engine(self):
        if self._sandbox_module is not None:
            engine = self._sandbox_module
        else:
            try:
                engine = importlib.import_module("eryx")
            except Exception:
                raise PluginRuntimeUnavailable(
                    "Optional Eryx WebAssembly runtime is not installed. No unsafe fallback is available."
                ) from None
        if not callable(getattr(engine, "Sandbox", None)) or not callable(
            getattr(engine, "ResourceLimits", None)
        ):
            raise PluginRuntimeUnavailable("Installed Eryx runtime does not expose the required API.")
        return engine

    @staticmethod
    def _guest_program(source: str, input_json: str) -> str:
        # The payload is embedded as a Python string literal containing JSON, not source code.
        payload_literal = repr(input_json)
        return (
            source.rstrip()
            + "\n\n"
            + "if not callable(globals().get('main')):\n"
            + "    raise TypeError('plugin must define main(payload)')\n"
            + f"__veio_input_json = {payload_literal}\n"
            + "import json as __veio_runtime_json\n"
            + "__veio_result = main(__veio_runtime_json.loads(__veio_input_json))\n"
        )

    @staticmethod
    def _result_text(result: Any, text_attr: str, raw_attr: str) -> str:
        """Read Eryx's decoded text fields, with a compatibility fallback for test doubles."""
        decoded = getattr(result, text_attr, None)
        if isinstance(decoded, str):
            return decoded
        raw = getattr(result, raw_attr, b"")
        if isinstance(raw, bytes):
            return raw.decode("utf-8", errors="replace")
        return str(raw or "")

    def execute(
        self,
        plugin_id: str,
        payload: dict[str, Any],
        *,
        authorize_request: Callable[[PluginExecutionRequest], bool] | None = None,
    ) -> dict[str, Any]:
        """Execute after central, one-use authorization for the exact code/input digests."""
        manifest, source, source_digest = self._plugin_files(plugin_id)
        if not self.is_plugin_enabled(plugin_id):
            raise PluginDisabledError("Plugin is disabled. Enable it in VEIO Settings before running.")
        request = self.prepare_execution_request(plugin_id, payload)
        if request.source_sha256 != source_digest:
            raise PluginValidationError("Plugin source changed while preparing execution.")
        input_json, _input_bytes = self._encode_json(
            payload, max_bytes=MAX_INPUT_BYTES, label="Plugin input"
        )
        if authorize_request is None:
            raise PluginApprovalRequired("A central approval callback is required before execution.")
        try:
            approved = authorize_request(request)
        except Exception:
            raise PluginApprovalRequired("The central approval request failed; execution was blocked.") from None
        if approved is not True:
            raise PluginApprovalRequired("Execution was not approved; no plugin code was run.")

        # Re-check after the user prompt: disabling while approval is open blocks this run.
        if not self.is_plugin_enabled(plugin_id):
            raise PluginDisabledError("Plugin was disabled before execution; the guest was not started.")
        self._publish_event("plugin.execution_started", {"plugin_id": plugin_id})
        try:
            engine = self._load_engine()
            limits = engine.ResourceLimits(
                execution_timeout_ms=EXECUTION_TIMEOUT_MS,
                callback_timeout_ms=CALLBACK_TIMEOUT_MS,
                max_memory_bytes=MAX_MEMORY_BYTES,
            )
            sandbox = engine.Sandbox(
                language="python",
                resource_limits=limits,
                network=None,
                callbacks=None,
                mcp=None,
                secrets=None,
                env=None,
                volumes=None,
                result_variable="__veio_result",
            )
            result = sandbox.execute(self._guest_program(source, input_json))
        except PluginRuntimeError:
            self._publish_event("plugin.execution_failed", {
                "plugin_id": plugin_id, "error_type": "runtime_unavailable",
            })
            raise
        except Exception as exc:
            self._publish_event("plugin.execution_failed", {
                "plugin_id": plugin_id, "error_type": type(exc).__name__,
            })
            raise PluginExecutionError(
                f"Plugin execution failed ({type(exc).__name__}); guest details were withheld."
            ) from None

        result_error = getattr(result, "result_error", None)
        if result_error:
            self._publish_event("plugin.execution_failed", {
                "plugin_id": plugin_id, "error_type": "invalid_result",
            })
            raise PluginExecutionError("Plugin did not return a JSON-serializable result.")
        if not hasattr(result, "result"):
            self._publish_event("plugin.execution_failed", {
                "plugin_id": plugin_id, "error_type": "invalid_result_object",
            })
            raise PluginExecutionError("The WebAssembly runtime returned an invalid result object.")
        plugin_result = result.result
        try:
            _result_json, result_bytes = self._encode_json(
                plugin_result, max_bytes=MAX_RESULT_BYTES, label="Plugin result"
            )
        except PluginValidationError:
            self._publish_event("plugin.execution_failed", {
                "plugin_id": plugin_id, "error_type": "invalid_output",
            })
            raise PluginExecutionError("Plugin result is not bounded JSON data.") from None

        self._publish_event("plugin.execution_completed", {"plugin_id": plugin_id})
        return {
            "plugin_id": manifest.plugin_id,
            "plugin_version": manifest.version,
            "result": plugin_result,
            "stdout": self._result_text(result, "stdout_text", "stdout")[:MAX_STDIO_CHARS],
            "stderr": self._result_text(result, "stderr_text", "stderr")[:MAX_STDIO_CHARS],
            "duration_ms": getattr(result, "duration_ms", None),
            "peak_memory_bytes": getattr(result, "peak_memory_bytes", None),
            "source_sha256": source_digest,
            "input_sha256": request.input_sha256,
            "result_bytes": len(result_bytes),
            "runtime": "eryx-wasm",
            "capabilities": [],
        }
