"""Local TalkingHead full-body renderer host for LUNA with the Qt avatar as fallback.

The web renderer is bundled with VEIO and never loads scripts from a CDN.
A user-selected GLB file is parsed in the local WebEngine page and is not
uploaded to a server. The user remains responsible for the model's license.
"""
from __future__ import annotations

import base64
import json
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QStackedLayout, QWidget

from .visual_avatar import VisualAvatar

try:
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    WEBENGINE_AVAILABLE = True
except ImportError:
    QWebEngineSettings = None
    QWebEngineView = None
    WEBENGINE_AVAILABLE = False


def _avatar_page_path() -> Path:
    """Return the bundled page in frozen builds or the Vite output in source builds."""
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        return Path(frozen_root) / "luna_avatar3d" / "dist" / "index.html"
    return Path(__file__).resolve().parents[1] / "luna_avatar3d" / "dist" / "index.html"


class LunaAvatarHost(QWidget):
    """TalkingHead surface that shares the same behavior controller as VRM and Qt."""

    contextMenuRequested = Signal()
    rendererModeChanged = Signal(str)
    avatarScriptRequested = Signal(str)

    def __init__(self, parent=None, controller: VisualAvatar | None = None):
        super().__init__(parent)
        self.setObjectName("lunaAvatarHost")
        self.setAccessibleName("LUNA 3D digital human")
        self.setAccessibleDescription("3D avatar preview with a local Mixamo GLB model loader")
        self.setFixedSize(276, 360)

        self._controller = controller or VisualAvatar(self)
        self._controller.setFixedSize(120, 140)
        self._controller.hide()
        self._controller.set_external_renderer_active(False)

        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._controller)

        self._view = None
        self._web_ready = False
        self._active = True
        self._fps_cap = 45
        self._virtual_prop_status = {
            "active": False, "prop": None, "hand": None, "ikApplied": False
        }
        self._model_status_attempts = 0
        self._pending_model_payload: tuple[str, str] | None = None
        self._model_status_timer = QTimer(self)
        self._model_status_timer.setInterval(500)
        self._model_status_timer.timeout.connect(self._poll_web_status)
        self.renderer_mode = "2d"

        page_path = _avatar_page_path()
        if WEBENGINE_AVAILABLE and page_path.is_file():
            self._create_web_view(page_path)
        else:
            self._stack.setCurrentWidget(self._controller)
            if not WEBENGINE_AVAILABLE:
                self.setToolTip("عارض 3D اختياري: ثبّت مكونات QtWebEngine؛ سيظل عارض Qt المتحرك متاحًا.")
            else:
                self.setToolTip("ابنِ الواجهة المحلية من luna_avatar3d باستخدام npm run build.")

        # AutoConnection executes immediately on the GUI thread and queues
        # requests emitted by ToolAgent/background workers onto this widget's thread.
        self.avatarScriptRequested.connect(self._run_avatar_script)
        self._bridge_timer = QTimer(self)
        self._bridge_timer.setInterval(40)
        self._bridge_timer.timeout.connect(self._sync_frame_to_web)
        self._bridge_timer.start()

    def _create_web_view(self, page_path: Path) -> None:
        try:
            view = QWebEngineView(self)
            settings = view.settings()
            if QWebEngineSettings is not None:
                settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
                settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
                settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
            view.page().setBackgroundColor(QColor(0, 0, 0, 0))
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda _pos: self.contextMenuRequested.emit())
            view.loadFinished.connect(self._on_web_load_finished)
            self._stack.addWidget(view)
            self._view = view
            view.setUrl(QUrl.fromLocalFile(str(page_path.resolve())))
            if self._active:
                self._stack.setCurrentWidget(view)
            self.renderer_mode = "3d-loading"
            self.rendererModeChanged.emit(self.renderer_mode)
            self.setToolTip("LUNA 3D — اسحب ملف GLB متوافق إلى الشخصية أو اضغط اختيار موديل")
        except Exception:
            self._view = None
            self.renderer_mode = "2d"
            self._controller.set_external_renderer_active(False)
            self._stack.setCurrentWidget(self._controller)

    def _on_web_load_finished(self, success: bool) -> None:
        self._web_ready = False
        if not success or self._view is None:
            self._use_qt_fallback()
            return
        # Page load completion is not model readiness: TalkingHead loads the
        # GLB asynchronously. Keep Qt visible until the model and MotionEngine
        # are both ready, otherwise a failed GLB leaves a blank 3D surface.
        self._model_status_attempts = 0
        self._model_status_timer.start()
        self._poll_web_status()

    def _poll_web_status(self) -> None:
        if self._view is None:
            self._model_status_timer.stop()
            return
        self._model_status_attempts += 1
        self._view.page().runJavaScript(
            "window.VEIOAvatar && window.VEIOAvatar.getStatus ? window.VEIOAvatar.getStatus() : null",
            self._on_web_capability_checked,
        )
        if self._model_status_attempts >= 240 and not self._web_ready:
            self._model_status_timer.stop()
            self._use_qt_fallback()

    def _on_web_capability_checked(self, status) -> None:
        if not isinstance(status, dict):
            return
        prop_status = status.get("virtualProps")
        if isinstance(prop_status, dict) and isinstance(prop_status.get("active"), bool):
            self._virtual_prop_status = {
                "active": prop_status["active"],
                "prop": str(prop_status.get("prop") or "") or None,
                "hand": str(prop_status.get("hand") or "") or None,
                "ikApplied": bool(prop_status.get("ikApplied", False)),
            }
        if status.get("webgl") is False or status.get("modelError"):
            self._model_status_timer.stop()
            self._use_qt_fallback()
            return
        if self._web_ready:
            # Duplicate "loaded" callbacks must not re-trigger mode switches.
            return
        if status.get("webgl") is True and status.get("loaded") is True:
            self._model_status_attempts = 0
            self._web_ready = True
            # A late JavaScript callback may arrive after the user explicitly
            # selected Qt fallback. Cache readiness, but never reactivate 3D
            # or resize the widget until TalkingHead is selected again.
            if not self._active:
                self.renderer_mode = "2d"
                self.rendererModeChanged.emit(self.renderer_mode)
                return
            self.renderer_mode = "3d"
            self._controller.set_external_renderer_active(True)
            self._stack.setCurrentWidget(self._view)
            if not self._bridge_timer.isActive():
                self._bridge_timer.start()
            self.set_frame_budget_fps(self._fps_cap)
            self.set_frame_budget_paused(False)
            self.rendererModeChanged.emit(self.renderer_mode)
            self._sync_frame_to_web()
            self._dispatch_pending_model()

    def _use_qt_fallback(self) -> None:
        was_active = self._active
        self._web_ready = False
        self._active = False
        bridge_timer = getattr(self, "_bridge_timer", None)
        if bridge_timer is not None:
            bridge_timer.stop()
        status_timer = getattr(self, "_model_status_timer", None)
        if status_timer is not None:
            status_timer.stop()
        self.renderer_mode = "2d"
        # If TalkingHead is inactive because VRM is currently rendering, the
        # shared behavior controller must keep ticking for that other renderer.
        if was_active:
            self._controller.set_external_renderer_active(False)
        self._stack.setCurrentWidget(self._controller)
        self.setFixedSize(120, 140)
        self.rendererModeChanged.emit(self.renderer_mode)
        self.setToolTip("عارض 3D غير متاح؛ يعمل أفاتار Qt الاحتياطي.")

    def _sync_frame_to_web(self) -> None:
        if not self._active or not self._web_ready or self._view is None:
            return
        try:
            payload = {
                "state": self._controller.state,
                "decision_id": self._controller.last_motion_decision_sequence,
                "decision": self._controller.last_motion_decision,
                "frame": self._controller.behavior_frame,
            }
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            self._view.page().runJavaScript(
                "window.VEIOAvatar && window.VEIOAvatar.applyState(" + encoded + ");"
            )
        except (TypeError, ValueError, RuntimeError):
            # A frame is presentation data; a bridge hiccup must not interrupt VEIO.
            return


    def _clear_active_visual_extensions(self) -> None:
        """Do not leave hidden props or notifications behind when switching renderers."""
        if self._active and self._web_ready and self._view is not None:
            self._dispatch_avatar_script(
                "window.VEIOAvatar && window.VEIOAvatar.clearVirtualProp();"
            )
            self._dispatch_avatar_script(
                "window.VEIOAvatar && window.VEIOAvatar.clearSideNotifications();"
            )
        self._virtual_prop_status = {
            "active": False, "prop": None, "hand": None, "ikApplied": False
        }

    def set_active(self, active: bool) -> None:
        """Switch WebEngine visibility without replacing the shared behavior controller."""
        active = bool(active)
        if not active and self._active:
            self._clear_active_visual_extensions()
        self._active = active
        if self._active:
            self.setFixedSize(276, 360)
            if self._web_ready and self._view is not None:
                self._stack.setCurrentWidget(self._view)
                if not self._bridge_timer.isActive():
                    self._bridge_timer.start()
                self.set_frame_budget_paused(False)
                self.renderer_mode = "3d"
            elif self._view is not None:
                self._stack.setCurrentWidget(self._controller)
                self.renderer_mode = "3d-loading"
        else:
            self._bridge_timer.stop()
            self.set_frame_budget_paused(True)
            self._stack.setCurrentWidget(self._controller)
        self.rendererModeChanged.emit(self.renderer_mode)

    def show_qt_fallback(self) -> None:
        if self._active:
            self._clear_active_visual_extensions()
        self._active = False
        self._bridge_timer.stop()
        self._model_status_timer.stop()
        self._controller.set_external_renderer_active(False)
        self._stack.setCurrentWidget(self._controller)
        self.renderer_mode = "2d"
        self.setFixedSize(120, 140)
        self.rendererModeChanged.emit(self.renderer_mode)

    def show_talkinghead(self) -> None:
        if self._view is None:
            self.show_qt_fallback()
            return
        self._active = True
        if not self._model_status_timer.isActive():
            self._model_status_attempts = 0
            self._model_status_timer.start()
            self._poll_web_status()
        self._controller.set_external_renderer_active(True)
        self.setFixedSize(276, 360)
        if self._web_ready:
            self._stack.setCurrentWidget(self._view)
            if not self._bridge_timer.isActive():
                self._bridge_timer.start()
            self.renderer_mode = "3d"
        else:
            self._stack.setCurrentWidget(self._controller)
            self.renderer_mode = "3d-loading"
        self.rendererModeChanged.emit(self.renderer_mode)

    def open_model_picker(self) -> None:
        if self._web_ready and self._view is not None:
            self._view.page().runJavaScript("document.getElementById('model-file')?.click();")

    def load_model_file(self, file_path: str | Path) -> bool:
        """Load a user-selected GLB through the local WebEngine bridge only.

        The model is limited to 10 MiB. Its bytes are passed to the bundled page;
        WebEngine is not granted access to the original path or a remote URL.
        """
        source = Path(file_path).expanduser().resolve()
        if self._view is None:
            raise RuntimeError("عارض TalkingHead المحلي غير متاح؛ سيظل أفاتار Qt الاحتياطي يعمل.")
        if source.suffix.lower() != ".glb" or not source.is_file():
            raise ValueError("اختَر ملف GLB محليًا صالحًا.")
        size = source.stat().st_size
        if size < 20 or size > 10 * 1024 * 1024:
            raise ValueError("حجم موديل GLB يجب أن يكون بين 20 بايت و10 MiB.")
        raw = source.read_bytes()
        magic, version, declared_length = struct.unpack("<4sII", raw[:12])
        if magic != b"glTF" or version != 2 or declared_length != len(raw):
            raise ValueError("ملف الشخصية ليس GLB 2.0 صالحًا أو أن طوله غير مطابق.")
        self._pending_model_payload = (base64.b64encode(raw).decode("ascii"), source.name)
        self.show_talkinghead()
        self._dispatch_pending_model()
        return True

    def _dispatch_pending_model(self) -> None:
        if self._pending_model_payload is None or not self._web_ready or self._view is None:
            return
        encoded, file_name = self._pending_model_payload
        self._pending_model_payload = None
        self._view.page().runJavaScript(
            "window.VEIOAvatar && window.VEIOAvatar.loadModelBase64("
            + json.dumps(encoded) + ", " + json.dumps(file_name) + ");"
        )

    def reset_model_view(self) -> None:
        if self._web_ready and self._view is not None:
            self._view.page().runJavaScript("window.VEIOAvatar && window.VEIOAvatar.resetView();")

    def _dispatch_avatar_script(self, script: str) -> bool:
        """Queue local avatar JavaScript on the WebEngine GUI thread."""
        if not self._active or not self._web_ready or self._view is None:
            return False
        try:
            self.avatarScriptRequested.emit(str(script))
            return True
        except RuntimeError:
            return False

    def _run_avatar_script(self, script: str) -> None:
        """GUI-thread slot for commands originating in the chat/tool worker."""
        if not self._active or not self._web_ready or self._view is None:
            return
        try:
            self._view.page().runJavaScript(str(script), self._on_avatar_script_result)
        except RuntimeError:
            return

    def _on_avatar_script_result(self, result) -> None:
        if isinstance(result, dict) and isinstance(result.get("active"), bool):
            self._virtual_prop_status = {
                "active": result["active"],
                "prop": str(result.get("prop") or "") or None,
                "hand": str(result.get("hand") or "") or None,
                "ikApplied": bool(result.get("ikApplied", False)),
            }
        elif result is True:
            self._virtual_prop_status = {
                "active": False, "prop": None, "hand": None, "ikApplied": False
            }

    def show_virtual_prop(self, prop: str, hand: str = "right") -> bool:
        """Queue a procedural phone/tablet/cup/stylus/laser/card attachment."""
        prop_id = str(prop or "").strip().lower()
        hand_id = str(hand or "right").strip().lower()
        if prop_id not in {"phone", "tablet", "cup", "stylus", "laser", "card"}:
            return False
        if hand_id not in {"left", "right"}:
            return False
        script = (
            "window.VEIOAvatar && window.VEIOAvatar.showVirtualProp("
            + json.dumps(prop_id) + "," + json.dumps(hand_id) + ");"
        )
        return self._dispatch_avatar_script(script)

    def clear_virtual_prop(self) -> bool:
        """Queue removal of the currently held procedural prop."""
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.clearVirtualProp();"
        )

    def transfer_virtual_prop(self, hand: str | None = None) -> bool:
        """Move the currently held prop to the opposite or an explicitly selected hand."""
        selected = None if hand is None or str(hand).strip().lower() in {"", "other", "opposite"} else str(hand).strip().lower()
        if selected not in {None, "left", "right"}:
            return False
        argument = "null" if selected is None else json.dumps(selected)
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.transferVirtualProp(" + argument + ");"
        )

    def notify_side_panel(
        self, title: str, body: str, tone: str = "neutral", ttl_ms: int = 6000
    ) -> bool:
        """Show a bounded, local-only 3D side panel beside LUNA."""
        tones = {"online", "warning", "danger", "neutral"}
        selected_tone = str(tone or "neutral").strip().lower()
        if selected_tone not in tones:
            selected_tone = "neutral"
        try:
            lifetime = int(ttl_ms)
        except (TypeError, ValueError, OverflowError):
            return False
        if isinstance(ttl_ms, bool) or lifetime < 0 or lifetime > 120_000:
            return False
        payload = {
            "title": str(title or "LUNA")[:48],
            "body": str(body or "")[:180],
            "tone": selected_tone,
            "ttlMs": lifetime,
        }
        if not payload["body"].strip():
            return False
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.notifySidePanel("
            + json.dumps(payload, ensure_ascii=False, allow_nan=False) + ");"
        )

    def clear_side_notifications(self) -> bool:
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.clearSideNotifications();"
        )

    def get_virtual_prop_status(self) -> dict:
        """Return the latest renderer-polled prop status and trigger a fresh read."""
        if self._active and self._web_ready and self._view is not None:
            self._dispatch_avatar_script(
                "window.VEIOAvatar && window.VEIOAvatar.getVirtualPropStatus();"
            )
        return {
            **self._virtual_prop_status,
            "renderer_ready": bool(self._active and self._web_ready and self._view is not None),
        }

    def set_performance_budget(self, profile) -> None:
        """Apply the same conservative profile to Qt motion and the 3D bridge."""
        if hasattr(profile, "behavior_tick_ms"):
            frame_interval_ms = int(profile.behavior_tick_ms)
            behavior_tick_ms = int(profile.behavior_tick_ms)
            effects_level = int(profile.effects_level)
            idle_motion = str(profile.idle_motion)
            viseme_smoothing_ms = int(profile.viseme_smoothing_ms)
        else:
            frame_interval_ms = max(16, min(100, int(profile)))
            behavior_tick_ms = frame_interval_ms
            effects_level = 0
            idle_motion = "reduced"
            viseme_smoothing_ms = 70
        timer = getattr(self, "_bridge_timer", None)
        if timer is not None:
            timer.setInterval(max(16, min(100, frame_interval_ms)))
        self._controller.set_performance_budget(
            frame_interval_ms,
            behavior_tick_ms,
            effects_level=effects_level,
            idle_motion=idle_motion,
            viseme_smoothing_ms=viseme_smoothing_ms,
        )

    def set_frame_budget_fps(self, fps_cap: int) -> bool:
        """Cap the real TalkingHead RAF loop on the 3D page (10-60 fps)."""
        fps = max(10, min(60, int(fps_cap)))
        self._fps_cap = fps
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.setFrameBudget("
            + "{'fpsCap': " + str(fps) + "});"
        )

    def set_frame_budget_paused(self, paused: bool) -> bool:
        """Pause or resume the 3D RAF loop when the avatar page is inactive."""
        flag = "true" if paused else "false"
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.setFrameBudget("
            + "{'paused': " + flag + "});"
        )

    def set_attention_target(self, x: float, y: float, duration_ms: int = 850) -> bool:
        """Apply a normalized semantic gaze target to the active TalkingHead page."""
        if not self._web_ready or self._view is None:
            return False
        nx = max(-1.0, min(1.0, float(x)))
        ny = max(-1.0, min(1.0, float(y)))
        width = max(1, self._view.width())
        height = max(1, self._view.height())
        px = int(round((nx + 1.0) * 0.5 * width))
        py = int(round((ny + 1.0) * 0.5 * height))
        duration = max(100, min(2500, int(duration_ms)))
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.lookAtScreen("
            + str(px) + "," + str(py) + "," + str(duration) + ");"
        )

    def look_at_screen_point(self, global_x: int, global_y: int, duration_ms: int = 850) -> bool:
        """Look toward a screen point selected by an approved screen-aware tool."""
        if not self._web_ready or self._view is None:
            return False
        point = self._view.mapFromGlobal(QPoint(int(global_x), int(global_y)))
        x = max(-2400, min(4800, int(point.x())))
        y = max(-1800, min(3600, int(point.y())))
        duration = max(100, min(2500, int(duration_ms)))
        return self._dispatch_avatar_script(
            "window.VEIOAvatar && window.VEIOAvatar.lookAtScreen("
            + str(x) + "," + str(y) + "," + str(duration) + ");"
        )

    @property
    def state(self) -> str:
        return self._controller.state

    def set_state(self, state: str) -> None:
        self._controller.set_state(state)

    def play_gesture(self, name: str) -> bool:
        return self._controller.play_gesture(name)

    @property
    def motion_enabled(self) -> bool:
        return self._controller.motion_enabled

    def set_motion_enabled(self, enabled: bool) -> None:
        self._controller.set_motion_enabled(enabled)

    @property
    def follow_cursor(self) -> bool:
        return self._controller.follow_cursor

    def set_follow_cursor(self, follow: bool) -> None:
        self._controller.set_follow_cursor(follow)

    def set_emotion(self, emotion: str, intensity: float = 0.55, confidence: float = 1.0,
                    duration: float = 3.5) -> bool:
        return self._controller.set_emotion(emotion, intensity, confidence, duration)

    def observe_user_text(self, text: str):
        return self._controller.observe_user_text(text)

    def observe_avatar_text(self, text: str):
        return self._controller.observe_avatar_text(text)

    def react(self, name: str, intensity: float = 1.0) -> bool:
        return self._controller.react(name, intensity)

    def set_attention_target(self, x, y=0.0) -> None:
        self._controller.set_attention_target(x, y)

    def set_viseme(self, name: str | None, weight: float = 0.0) -> None:
        self._controller.set_viseme(name, weight)

    def set_audio_level(self, level: float) -> None:
        self._controller.set_audio_level(level)

    @property
    def behavior_frame(self) -> dict:
        return self._controller.behavior_frame

    @property
    def last_motion_decision(self):
        return self._controller.last_motion_decision


    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        if not self._controller._greeted:
            self._controller._greeted = True
            self._controller.react("greeting", 0.48)
            QTimer.singleShot(900, lambda: self._controller.play_gesture("wave"))

    def closeEvent(self, event):  # noqa: N802 - Qt override
        self._bridge_timer.stop()
        self._controller.set_external_renderer_active(False)
        super().closeEvent(event)
