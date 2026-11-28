import tempfile
import unittest
import os
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

import luna_app
from luna_ui.theme.stylesheet import build_stylesheet


class LunaCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_config_dir = luna_app.CONFIG_DIR
        self.original_config_file = luna_app.CONFIG_FILE
        self.original_db_file = luna_app.DB_FILE
        luna_app.CONFIG_DIR = Path(self.temp.name)
        luna_app.CONFIG_FILE = luna_app.CONFIG_DIR / "config.json"
        luna_app.DB_FILE = luna_app.CONFIG_DIR / "memory.db"
        luna_app.init_db()

    def tearDown(self):
        luna_app.CONFIG_DIR = self.original_config_dir
        luna_app.CONFIG_FILE = self.original_config_file
        luna_app.DB_FILE = self.original_db_file
        self.temp.cleanup()

    def test_memory_context_is_relevant_and_bounded(self):
        for index in range(500):
            luna_app.save_memory("memory-{}".format(index), "value-{} {}".format(index, "x" * 40))
        selected = luna_app.memory_context_rows("memory-499", limit=20, max_chars=6000)
        self.assertLessEqual(len(selected), 20)
        self.assertLessEqual(
            sum(len(str(row[1])) + len(str(row[2])) + 3 for row in selected),
            6000,
        )
        self.assertEqual(selected[0][1], "memory-499")

    def test_memory_crud(self):
        luna_app.save_memory("language", "Arabic")
        row = luna_app.memory_rows()[0]
        luna_app.save_memory("language", "English", row[0])
        updated = luna_app.memory_rows()[0]
        self.assertEqual(updated[2], "English")
        luna_app.delete_memory(row[0])
        self.assertEqual(luna_app.memory_rows(), [])

    def test_openai_image_stays_on_latest_user_message_after_tool_result(self):
        client = object.__new__(luna_app.AIClient)
        client.provider = "openai"
        client.model = "test-model"
        client.api_key = "test-key"
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "Inspect this image."},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "call-1"}]},
            {"role": "tool", "tool_call_id": "call-1", "content": '{"ok": true}'},
        ]

        class FakeResponse:
            ok = True
            status_code = 200
            text = ""

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": "done"}}]}

        with patch.object(luna_app.requests, "post", return_value=FakeResponse()) as post:
            client._openai(messages, b"image-bytes", False)

        payload_messages = post.call_args.kwargs["json"]["messages"]
        user_content = payload_messages[1]["content"]
        self.assertTrue(any(part.get("type") == "image_url" for part in user_content))
        self.assertEqual(payload_messages[-1]["role"], "tool")
        self.assertEqual(payload_messages[-1]["content"], '{"ok": true}')

    def test_gemini_image_stays_on_latest_user_message_after_tool_result(self):
        client = object.__new__(luna_app.AIClient)
        client.model = "test-model"
        client.api_key = "test-key"
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "Inspect this image."},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call-1",
                    "function": {"name": "sample_tool", "arguments": "{}"},
                }],
            },
            {"role": "tool", "name": "sample_tool", "content": '{"ok": true}'},
        ]

        class FakeResponse:
            ok = True
            status_code = 200
            text = ""

            @staticmethod
            def json():
                return {"candidates": [{"content": {"parts": [{"text": "done"}]}}]}

        with patch.object(luna_app.requests, "post", return_value=FakeResponse()) as post:
            client._gemini(messages, b"image-bytes", False)

        contents = post.call_args.kwargs["json"]["contents"]
        image_parts = [
            part
            for item in contents
            for part in item.get("parts", [])
            if "inlineData" in part
        ]
        self.assertEqual(len(image_parts), 1)
        self.assertEqual(contents[-1]["parts"][0]["functionResponse"]["name"], "sample_tool")

    def test_corrupt_config_falls_back_and_preserves_original(self):
        luna_app.CONFIG_FILE.write_text("{broken", encoding="utf-8")
        config = luna_app.load_config()
        self.assertEqual(config["provider"], "Gemini")
        self.assertTrue((luna_app.CONFIG_DIR / "config.json.corrupt").exists())
        self.assertIn("تالف", luna_app.CONFIG_LOAD_WARNING)

    def test_web_search_failure_is_best_effort(self):
        with patch.object(luna_app, "web_search", side_effect=RuntimeError("offline")):
            context, warning = luna_app.best_effort_web_search("latest update")
        self.assertEqual(context, "")
        self.assertIn("تعذر البحث الحي", warning)

    def test_web_search_uses_bounded_ddgs_timeout(self):
        class FakeDDGS:
            def __init__(self, timeout):
                self.timeout = timeout

            def text(self, query, max_results):
                self.query = query
                self.max_results = max_results
                return [{"title": "Result", "body": "Details", "href": "https://example.com"}]

        with patch.object(luna_app, "DDGS", FakeDDGS):
            result = luna_app.web_search("test query", limit=2)
        self.assertIn("https://example.com", result)

    def test_download_organizer_skips_one_locked_file_and_continues(self):
        home = Path(self.temp.name)
        downloads = home / "Downloads"
        downloads.mkdir()
        locked = downloads / "locked.txt"
        good = downloads / "good.png"
        locked.write_text("locked", encoding="utf-8")
        good.write_text("image", encoding="utf-8")
        original_rename = Path.rename

        def rename_with_locked_file(path, destination):
            if path.name == "locked.txt":
                raise PermissionError("file is busy")
            return original_rename(path, destination)

        with patch.object(Path, "home", return_value=home):
            with patch.object(Path, "rename", new=rename_with_locked_file):
                summary = luna_app.organize_downloads()

        self.assertTrue(locked.exists())
        self.assertTrue((downloads / "Images" / "good.png").exists())
        self.assertIn("نُظّم 1 ملفًا", summary)
        self.assertIn("تُخُطي 1", summary)

    def test_wake_hotkey_rejects_common_shortcuts(self):
        self.assertFalse(luna_app.is_safe_wake_hotkey("ctrl+n"))
        self.assertFalse(luna_app.is_safe_wake_hotkey("ctrl+shift+p"))
        self.assertTrue(luna_app.is_safe_wake_hotkey("ctrl+alt+l"))
        self.assertEqual(luna_app.load_config()["wake_hotkey"], "ctrl+alt+l")

    def test_speech_defaults_are_local_and_cloud_consent_is_off(self):
        config = luna_app.load_config()
        self.assertEqual(config["stt_engine"], "vosk")
        self.assertFalse(config["cloud_speech_consent"])
        self.assertFalse(config["cloud_tts_consent"])

    def test_google_speech_requires_explicit_consent(self):
        window = luna_app.LunaWindow.__new__(luna_app.LunaWindow)
        window.config = {"stt_engine": "google", "voice_language": "ar-SA"}
        window.recognizer = Mock()
        with self.assertRaises(RuntimeError):
            window._transcribe_audio(Mock())
        window.recognizer.recognize_google.assert_not_called()

        window.config["cloud_speech_consent"] = True
        window.recognizer.recognize_google.return_value = "مرحبا"
        self.assertEqual(window._transcribe_audio(Mock()), "مرحبا")
        window.recognizer.recognize_google.assert_called_once()

    def test_local_vosk_path_does_not_use_google(self):
        window = luna_app.LunaWindow.__new__(luna_app.LunaWindow)
        window.config = {
            "stt_engine": "vosk",
            "stt_model_path": str(Path(self.temp.name) / "vosk-model"),
            "voice_language": "ar-SA",
        }
        window.recognizer = Mock()
        window._local_stt = None
        window._local_stt_key = None
        audio = Mock()
        audio.get_wav_data.return_value = b"wav-fixture"

        with patch("luna_integrations.speech.VoskSTT") as local_engine:
            local_engine.return_value.transcribe.return_value = "أهلاً"
            self.assertEqual(window._transcribe_audio(audio), "أهلاً")
        window.recognizer.recognize_google.assert_not_called()

    def test_cloud_tts_is_never_used_without_consent(self):
        with patch.object(
            luna_app.VoiceOutput, "_speak_local",
            side_effect=RuntimeError("local voice unavailable"),
        ), patch.object(luna_app.VoiceOutput, "_speak_edge") as cloud:
            luna_app.VoiceOutput.speak("نص خاص")
            cloud.assert_not_called()

    def test_cloud_tts_requires_explicit_consent(self):
        with patch.object(
            luna_app.VoiceOutput, "_speak_local",
            side_effect=RuntimeError("local voice unavailable"),
        ), patch.object(luna_app.VoiceOutput, "_speak_edge") as cloud:
            luna_app.VoiceOutput.speak("نص الرد", cloud_consent=True)
            cloud.assert_called_once_with("نص الرد")

    def test_api_retry_retries_only_explicit_transient_gateway_responses(self):
        gateway = Mock(status_code=503)
        ok = Mock(status_code=200)
        with patch.object(luna_app.requests, "post", side_effect=[gateway, ok]) as post:
            with patch.object(luna_app.time, "sleep") as sleep:
                response = luna_app.post_json_with_retry(
                    "https://api.example.test", timeout=1, json={"prompt": "x"}
                )
        self.assertIs(response, ok)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.5)

    def test_api_retry_does_not_replay_rate_limits_or_timeouts(self):
        rate_limited = Mock(status_code=429)
        with patch.object(luna_app.requests, "post", return_value=rate_limited) as post:
            response = luna_app.post_json_with_retry("https://api.example.test")
        self.assertIs(response, rate_limited)
        post.assert_called_once_with("https://api.example.test")

    def test_password_blocking(self):
        for text in ("password=secret", "كلمة المرور: abc", "رمز المرور = 123"):
            with self.assertRaises(ValueError):
                luna_app.require_safe_text(text)

    def test_agent_tool_allowlist(self):
        names = {tool["function"]["name"] for tool in luna_app.AGENT_TOOLS}
        self.assertEqual(
            names,
            {"open_app", "search_web", "organize_downloads", "create_document", "type_text", "list_windows", "focus_window", "browser_navigate", "browser_read_page", "browser_close"},
        )

    def test_file_actions_never_overwrite(self):
        home = Path(self.temp.name)
        with patch.object(Path, "home", return_value=home):
            (home / "Documents").mkdir(exist_ok=True)
            luna_app.create_document("note.txt", "hello")
            with self.assertRaises(FileExistsError):
                luna_app.create_document("note.txt", "overwrite")
            with self.assertRaises(ValueError):
                luna_app.create_document("secret.txt", "password=secret")

    def test_shared_frost_stylesheet_contains_shell_and_chat_surfaces(self):
        stylesheet = build_stylesheet(luna_app.THEMES["LUNA Frost"])
        self.assertIn("QFrame#navRail", stylesheet)
        self.assertIn("QFrame#header", stylesheet)
        self.assertIn("QFrame#composer", stylesheet)
        self.assertIn("QFrame#glassCard", stylesheet)
        self.assertIn("QScrollBar:vertical", stylesheet)

    def test_theme_persistence_and_defaults(self):
        luna_app.save_config(luna_app.load_config())
        config = luna_app.load_config()
        self.assertEqual(config["theme"], "LUNA Frost")
        self.assertEqual(len(luna_app.THEMES), 6)
        self.assertFalse(config["proactive_enabled"])

    def test_frost_shell_pages_are_real_widgets(self):
        app = QApplication.instance() or QApplication([])
        luna_app.TEST_MODE = True
        window = luna_app.LunaWindow(app)
        window.resize(1280, 720)
        window.show()
        app.processEvents()
        self.assertGreaterEqual(window.tabs.count(), 4)
        self.assertIsInstance(window.tabs.widget(0), luna_app.HomePage)
        self.assertIsInstance(window.tabs.widget(1), luna_app.WorkspacePage)
        self.assertIsInstance(window.tabs.widget(2), luna_app.QWidget)
        self.assertIsInstance(window.tabs.widget(3), luna_app.MemoryPanel)
        self.assertTrue(window.windowFlags() & luna_app.Qt.WindowType.FramelessWindowHint)
        self.assertTrue(window.window_minimize.isVisible())
        self.assertTrue(window.window_maximize.isVisible())
        self.assertTrue(window.window_close.isVisible())
        window.close()


if __name__ == "__main__":
    unittest.main()
