import io
import tempfile
import unittest
import subprocess
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from control_tower.database import Database, SCHEMA_VERSION
from control_tower.backup_schedule import backup_reminder_due
from control_tower.services import ControlTowerService, contains_secret
from control_tower.git_foundation import GitFoundation
from control_tower_cli import read_sensitive_input, build_parser
from control_tower.dependency_audit import DependencyAuditor
from control_tower.quality_reporting import build_quality_report


class ControlTowerCLISensitiveInputTests(unittest.TestCase):
    def test_prompt_can_be_read_from_stdin(self):
        with patch("control_tower_cli.sys.stdin", io.StringIO("private handoff text")):
            self.assertEqual(read_sensitive_input(prompt_stdin=True), "private handoff text")

    def test_prompt_can_be_read_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prompt.txt"
            path.write_text("private file content", encoding="utf-8")
            self.assertEqual(read_sensitive_input(str(path)), "private file content")

    def test_cli_no_longer_accepts_prompt_as_literal_argument(self):
        parser = build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args([
                "handoff-create", "1", "objective", "--prompt", "sensitive literal"
            ])
        args = parser.parse_args([
            "handoff-create", "1", "objective", "--prompt-stdin"
        ])
        self.assertTrue(args.prompt_stdin)


class ControlTowerCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "tower.db")
        self.db.initialize()
        self.service = ControlTowerService(self.db)

    def tearDown(self):
        # A leaked SQLite handle must fail cleanup instead of being hidden.
        self.temp.cleanup()

    def test_project_and_task_lifecycle(self):
        project_id = self.service.create_project("Control Tower", "Internal management")
        task_id = self.service.create_task(project_id, "Build UI", "PySide6 desktop UI")
        self.service.transition_task(task_id, "READY")
        self.service.transition_task(task_id, "IN_PROGRESS")
        with self.assertRaises(ValueError):
            self.service.transition_task(task_id, "DONE")
        self.service.transition_task(task_id, "IN_REVIEW")
        self.service.transition_task(task_id, "DONE")
        tasks = self.service.list_tasks(project_id)
        self.assertEqual(tasks[0]["state"], "DONE")

    def test_provider_cannot_enable_unverified(self):
        provider_id = self.service.register_provider("Gemini", "Browser assistant", "https://gemini.google.com")
        with self.assertRaises(ValueError):
            self.service.set_provider_enabled(provider_id, True)

    def test_handoff_blocks_confidential_and_secret(self):
        provider_id = self.service.register_provider("ChatGPT", "Browser", "https://chatgpt.com")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE providers SET eligible=1,enabled=1,state='AVAILABLE' WHERE id=?",
                (provider_id,),
            )
        for data_class in ("CONFIDENTIAL", "SECRET"):
            with self.assertRaises(ValueError):
                self.service.create_handoff(None, provider_id, "Review", "ANALYSIS", data_class, "Analyze the brief.")

    def test_handoff_secret_detection(self):
        provider_id = self.service.register_provider("ChatGPT", "Browser", "https://chatgpt.com")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE providers SET eligible=1,enabled=1,state='AVAILABLE' WHERE id=?",
                (provider_id,),
            )
        with self.assertRaises(ValueError):
            self.service.create_handoff(None, provider_id, "Review", "ANALYSIS", "PUBLIC",
                                        "api_key=sample-secret")
        self.assertTrue(contains_secret("github_token=ghp_abcdefghijklmnopqrstuv"))

    def test_handoff_and_response_recording(self):
        provider_id = self.service.register_provider("ChatGPT", "Browser", "https://chatgpt.com")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE providers SET eligible=1,enabled=1,state='AVAILABLE' WHERE id=?",
                (provider_id,),
            )
        handoff_id = self.service.create_handoff(
            None, provider_id, "Review architecture", "CODE_REVIEW", "PUBLIC",
            "Review the architecture and provide findings.",
        )
        self.service.save_handoff_response(handoff_id, "Approved with minor changes.")
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT status,response,delivered_at FROM handoffs WHERE id=?", (handoff_id,)
            ).fetchone()
        self.assertEqual(row["status"], "RESPONSE_CAPTURED")
        self.assertEqual(row["response"], "Approved with minor changes.")
        self.assertIsNone(row["delivered_at"])
        with self.assertRaises(ValueError):
            self.service.save_handoff_response(handoff_id, "A replacement response.")
        with self.db.session() as conn:
            unchanged = conn.execute(
                "SELECT response,delivered_at FROM handoffs WHERE id=?", (handoff_id,)
            ).fetchone()
        self.assertEqual(unchanged["response"], "Approved with minor changes.")
        self.assertIsNone(unchanged["delivered_at"])

    def test_audit_failure_rolls_back_project_creation(self):
        with patch.object(self.service, "_insert_audit", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.service.create_project("Atomic audit", "")
        self.assertEqual(self.service.list_projects(), [])
        self.assertEqual(self.service.audit_rows(), [])

    def test_review_creation_and_single_resolution(self):
        review_id = self.service.create_review(None, None, None, "Architecture review")
        self.service.resolve_review(review_id, "APPROVED", "Looks good.")
        with self.assertRaises(ValueError):
            self.service.resolve_review(review_id, "REJECTED", "Changed decision.")
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT status,reason FROM reviews WHERE id=?", (review_id,)
            ).fetchone()
        self.assertEqual(row["status"], "APPROVED")
        self.assertEqual(row["reason"], "Looks good.")

    def test_usage_unit_and_period_validation(self):
        provider_id = self.service.register_provider("Usage Test", "API")
        usage_id = self.service.record_usage(provider_id, "REQUEST", 12, "requests", "2026-11")
        self.assertGreater(usage_id, 0)
        for unit, period in (
            ("", "2026-11"),
            ("requests", "2026-13"),
            ("requests", "Nov 2026"),
        ):
            with self.assertRaises(ValueError):
                self.service.record_usage(provider_id, "REQUEST", 1, unit, period)

    def test_read_helpers_release_database_connections(self):
        self.service.create_project("Connection Lifecycle", "")
        self.service.list_projects()
        self.service.list_tasks()
        self.service.list_members()
        self.service.list_providers()
        self.service.dashboard()
        self.service.audit_rows()
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_database_migrates_from_previous_schema_version(self):
        with self.db.session() as conn:
            conn.execute(
                "UPDATE meta SET value='1' WHERE key='schema_version'"
            )
            conn.execute("DROP INDEX IF EXISTS idx_audit_created_id")
        self.db.initialize()
        with self.db.session() as conn:
            version = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()["value"]
            index = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_audit_created_id'"
            ).fetchone()
        self.assertEqual(version, str(SCHEMA_VERSION))
        self.assertIsNotNone(index)

    def test_database_refuses_newer_schema_version(self):
        with self.db.session() as conn:
            conn.execute(
                "UPDATE meta SET value='999' WHERE key='schema_version'"
            )
        with self.assertRaises(RuntimeError):
            self.db.initialize()

    def test_database_integrity_and_backup(self):
        project_id = self.service.create_project("Backup Test", "")
        self.assertEqual(self.db.integrity_check(), "ok")
        backup = self.db.backup(Path(self.temp.name) / "backup.db")
        self.assertTrue(backup.exists())
        backup_db = Database(backup)
        self.assertEqual(backup_db.integrity_check(), "ok")

    def test_handoff_schema_default_is_ready_for_user(self):
        provider_id = self.service.register_provider("Default Status", "AI")
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO handoffs(provider_id,objective,request_type,data_class,prompt,prompt_sha256) "
                "VALUES (?,?,?,?,?,?)",
                (provider_id, "Review", "ANALYSIS", "PUBLIC", "Review this.", "digest"),
            )
            row = conn.execute(
                "SELECT status FROM handoffs WHERE id=?", (cursor.lastrowid,)
            ).fetchone()
        self.assertEqual(row["status"], "READY_FOR_USER")

    def test_schema_v3_migrates_legacy_draft_handoffs(self):
        provider_id = self.service.register_provider("Legacy Status", "AI")
        with self.db.transaction() as conn:
            conn.execute("DROP TRIGGER IF EXISTS trg_handoffs_default_ready")
            cursor = conn.execute(
                "INSERT INTO handoffs(provider_id,objective,request_type,data_class,prompt,prompt_sha256,status) "
                "VALUES (?,?,?,?,?,?,?)",
                (provider_id, "Old draft", "ANALYSIS", "PUBLIC", "Review this.", "digest", "DRAFT"),
            )
            handoff_id = int(cursor.lastrowid)
            conn.execute(
                "UPDATE meta SET value='2' WHERE key='schema_version'"
            )
        self.db.initialize()
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT status FROM handoffs WHERE id=?", (handoff_id,)
            ).fetchone()
            trigger = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name='trg_handoffs_default_ready'"
            ).fetchone()
        self.assertEqual(row["status"], "READY_FOR_USER")
        self.assertIsNotNone(trigger)

    def test_backup_reminder_policy(self):
        now = datetime(2026, 11, 27, 12, 0, 0)
        self.assertTrue(backup_reminder_due(None, None, now, 7))
        self.assertFalse(backup_reminder_due(now - timedelta(days=2), None, now, 7))
        self.assertTrue(backup_reminder_due(now - timedelta(days=7), None, now, 7))
        self.assertFalse(backup_reminder_due(
            now - timedelta(days=30), now - timedelta(hours=2), now, 7
        ))
        self.assertTrue(backup_reminder_due(
            now - timedelta(days=30), now - timedelta(hours=24), now, 7
        ))

    def test_backup_reminder_rejects_unsafe_intervals(self):
        now = datetime(2026, 11, 27, 12, 0, 0)
        for interval in (0, -1, 91, True, 7.5):
            with self.assertRaises(ValueError):
                backup_reminder_due(None, None, now, interval)

    @unittest.skipUnless(shutil.which("git"), "Git executable is required")
    def test_git_quality_report_is_read_only_and_detects_clean_repository(self):
        repository = Path(self.temp.name) / "repo"
        repository.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(repository)], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(repository), "config", "user.name", "LUNA Tests"], check=True)
        subprocess.run(["git", "-C", str(repository), "config", "user.email", "luna-tests@example.invalid"], check=True)
        (repository / "README.md").write_text("LUNA\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repository), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repository), "commit", "-m", "Initial"], check=True,
                       capture_output=True, text=True)

        report = GitFoundation(repository).quality_report()

        self.assertEqual(report["branch"], "main")
        self.assertEqual(report["staged_changes"], 0)
        self.assertEqual(report["unstaged_changes"], 0)
        self.assertEqual(report["untracked_files"], 0)
        self.assertTrue(report["read_only"])
        self.assertTrue(all(item["status"] == "PASS" for item in report["checks"]))

    @unittest.skipUnless(shutil.which("git"), "Git executable is required")
    def test_git_quality_report_detects_trailing_whitespace_without_modifying_files(self):
        repository = Path(self.temp.name) / "repo"
        repository.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(repository)], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(repository), "config", "user.name", "LUNA Tests"], check=True)
        subprocess.run(["git", "-C", str(repository), "config", "user.email", "luna-tests@example.invalid"], check=True)
        target = repository / "sample.py"
        target.write_text("value = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repository), "add", "sample.py"], check=True)
        subprocess.run(["git", "-C", str(repository), "commit", "-m", "Initial"], check=True,
                       capture_output=True, text=True)
        target.write_text("value = 1  \n", encoding="utf-8")

        report = GitFoundation(repository).quality_report()

        whitespace = next(item for item in report["checks"] if item["name"] == "Whitespace errors")
        self.assertEqual(whitespace["status"], "FAIL")
        self.assertEqual(target.read_text(encoding="utf-8"), "value = 1  \n")

    def test_dashboard_counts_real_records(self):
        project_id = self.service.create_project("Dashboard", "")
        task_id = self.service.create_task(project_id, "Task", "")
        dashboard = self.service.dashboard()
        self.assertEqual(dashboard["projects"], 1)
        self.assertEqual(dashboard["active_tasks"], 1)
        self.assertIsNone(dashboard["overdue_tasks"])




class DependencyAuditorTests(unittest.TestCase):
    def test_exact_pins_and_unpinned_packages_are_classified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text(
                "requests==2.32.0\nPySide6>=6.10\nrich\n", encoding="utf-8"
            )
            report = DependencyAuditor(root).scan()
        codes = [item["code"] for item in report["findings"]]
        self.assertIn("EXACT_PIN", codes)
        self.assertIn("OPEN_RANGE", codes)
        self.assertIn("UNPINNED", codes)
        self.assertTrue(report["read_only"])
        self.assertFalse(report["network_used"])

    def test_nested_requirements_are_scanned_and_conflicts_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("-r extras/requirements-extra.txt\n", encoding="utf-8")
            (root / "extras").mkdir()
            (root / "extras" / "requirements-extra.txt").write_text(
                "requests==2.31.0\n", encoding="utf-8"
            )
            (root / "requirements-dev.txt").write_text("requests==2.32.0\n", encoding="utf-8")
            report = DependencyAuditor(root).scan()
        self.assertEqual(report["manifest_count"], 3)
        self.assertIn("CONFLICTING_DECLARATIONS", [item["code"] for item in report["findings"]])

    def test_missing_nested_manifest_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("-r missing.txt\n", encoding="utf-8")
            report = DependencyAuditor(root).scan()
        self.assertIn("INVALID_INCLUDE", [item["code"] for item in report["findings"]])

    def test_direct_url_is_flagged_without_network_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text(
                "sample @ https://example.invalid/sample.whl\n", encoding="utf-8"
            )
            report = DependencyAuditor(root).scan()
        self.assertIn("DIRECT_URL", [item["code"] for item in report["findings"]])
        self.assertFalse(report["network_used"])


class ReleaseManagerTests(unittest.TestCase):
    def test_semantic_version_comparison(self):
        from control_tower.release_manager import parse_version
        self.assertGreater(parse_version("v1.4.1"), parse_version("1.4.0"))
        self.assertEqual(parse_version("1.4.0"), parse_version("v1.4.0"))
        with self.assertRaises(ValueError):
            parse_version("latest")

    def test_release_check_reports_update_without_installing(self):
        import json
        from unittest.mock import patch
        from control_tower.release_manager import ReleaseManager

        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "tag_name": "v1.4.1",
                    "html_url": "https://github.com/abanoubnabil0789-hue/LUNA-LABS/releases/tag/v1.4.1",
                }).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("1.4.0", encoding="utf-8")
            with patch("control_tower.release_manager.urlopen", return_value=Response()):
                result = ReleaseManager(root, "abanoubnabil0789-hue/LUNA-LABS").check_for_update()
        self.assertEqual(result["status"], "update_available")
        self.assertTrue(result["check_only"])
        self.assertEqual(result["latest_version"], "v1.4.1")

    def test_release_check_rejects_untrusted_release_url(self):
        import json
        from unittest.mock import patch
        from control_tower.release_manager import ReleaseManager

        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "tag_name": "1.4.0",
                    "html_url": "https://example.invalid/fake",
                }).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("1.4.0", encoding="utf-8")
            with patch("control_tower.release_manager.urlopen", return_value=Response()):
                result = ReleaseManager(root, "abanoubnabil0789-hue/LUNA-LABS").check_for_update()
        self.assertEqual(result["status"], "up_to_date")
        self.assertIsNone(result["release_url"])



class DatabaseRestoreTests(unittest.TestCase):
    def test_restore_valid_backup_and_preserve_pre_restore_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = Database(root / "live.db")
            live.initialize()
            service = ControlTowerService(live)
            service.create_project("Before backup", "Keep this record")
            backup = live.backup(root / "restore-point.db")
            service.create_project("After backup", "Must be preserved in safety copy")

            result = live.restore_from(backup, root / "safety" / "before-restore.db")

            restored_names = [item["name"] for item in service.list_projects()]
            self.assertEqual(restored_names, ["Before backup"])
            self.assertEqual(result["integrity"], "ok")
            safety_db = Database(Path(result["safety_backup"]))
            safety_names = [item["name"] for item in ControlTowerService(safety_db).list_projects()]
            self.assertIn("After backup", safety_names)
            self.assertEqual(safety_db.integrity_check(), "ok")

    def test_restore_rejects_corrupt_file_before_creating_safety_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = Database(root / "live.db")
            live.initialize()
            corrupt = root / "corrupt.db"
            corrupt.write_text("not a sqlite database", encoding="utf-8")
            safety = root / "safety.db"
            with self.assertRaises(ValueError):
                live.restore_from(corrupt, safety)
            self.assertFalse(safety.exists())

    def test_restore_refuses_to_overwrite_existing_safety_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = Database(root / "live.db")
            live.initialize()
            backup = live.backup(root / "backup.db")
            safety = root / "safety.db"
            safety.write_text("keep existing file", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                live.restore_from(backup, safety)
            self.assertEqual(safety.read_text(encoding="utf-8"), "keep existing file")




class QualityReportingTests(unittest.TestCase):
    def test_report_fails_when_a_quality_check_fails(self):
        report = build_quality_report(
            {
                "repository": "repo",
                "branch": "feature",
                "head": "abc",
                "staged_changes": 0,
                "unstaged_changes": 0,
                "untracked_files": 0,
                "checks": [{"status": "FAIL", "name": "Whitespace", "detail": "bad"}],
            },
            {"manifest_count": 1, "counts": {"PASS": 2, "WARN": 0, "FAIL": 0}, "findings": []},
            "1.4.0",
        )
        self.assertEqual(report["overall"], "FAIL")
        self.assertEqual(report["version"], "1.4.0")

    def test_report_warns_for_dirty_working_tree_or_dependency_warnings(self):
        report = build_quality_report(
            {
                "branch": "feature",
                "staged_changes": 1,
                "unstaged_changes": 0,
                "untracked_files": 0,
                "checks": [{"status": "PASS", "name": "Git", "detail": "ok"}],
            },
            {
                "manifest_count": 2,
                "counts": {"PASS": 3, "WARN": 1, "FAIL": 0},
                "findings": [{"status": "WARN", "code": "UNPINNED"}],
            },
            "1.4.0",
        )
        self.assertEqual(report["overall"], "WARN")
        self.assertEqual(len(report["dependency_findings"]), 1)

    def test_report_passes_when_all_checks_are_clean(self):
        report = build_quality_report(
            {
                "branch": "main",
                "staged_changes": 0,
                "unstaged_changes": 0,
                "untracked_files": 0,
                "checks": [{"status": "PASS", "name": "Git", "detail": "clean"}],
            },
            {"manifest_count": 1, "counts": {"PASS": 2, "WARN": 0, "FAIL": 0}, "findings": []},
            "1.4.0",
        )
        self.assertEqual(report["overall"], "PASS")


if __name__ == "__main__":
    unittest.main()
