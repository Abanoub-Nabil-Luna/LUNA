import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


SCHEMA_VERSION = 3


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    specialties TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'MEDIUM',
    owner_id INTEGER,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(owner_id) REFERENCES members(id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    assignee_id INTEGER,
    priority TEXT NOT NULL DEFAULT 'MEDIUM',
    state TEXT NOT NULL DEFAULT 'BACKLOG',
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY(assignee_id) REFERENCES members(id)
);
CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    old_state TEXT,
    new_state TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    service_type TEXT NOT NULL,
    official_url TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    eligible INTEGER NOT NULL DEFAULT 0 CHECK(eligible IN (0,1)),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    state TEXT NOT NULL DEFAULT 'UNVERIFIED',
    quota_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    notes TEXT NOT NULL DEFAULT '',
    last_reviewed_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    provider_id INTEGER NOT NULL,
    objective TEXT NOT NULL,
    request_type TEXT NOT NULL,
    data_class TEXT NOT NULL,
    prompt TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'READY_FOR_USER',
    response TEXT NOT NULL DEFAULT '',
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    delivered_at TEXT,
    FOREIGN KEY(task_id) REFERENCES tasks(id),
    FOREIGN KEY(provider_id) REFERENCES providers(id)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    handoff_id INTEGER,
    reviewer_id INTEGER,
    status TEXT NOT NULL DEFAULT 'PENDING',
    summary TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT,
    FOREIGN KEY(task_id) REFERENCES tasks(id),
    FOREIGN KEY(handoff_id) REFERENCES handoffs(id),
    FOREIGN KEY(reviewer_id) REFERENCES members(id)
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL,
    approved INTEGER NOT NULL CHECK(approved IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER NOT NULL,
    usage_type TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount>=0),
    unit TEXT NOT NULL,
    period TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(provider_id) REFERENCES providers(id)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    operation TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    result TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_handoff_status ON handoffs(status);
"""


def _migrate_1_to_2(conn: sqlite3.Connection) -> None:
    """Index the stable audit ordering used by the audit timeline."""
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_created_id "
        "ON audit_log(created_at DESC, id DESC)"
    )


def _migrate_2_to_3(conn: sqlite3.Connection) -> None:
    """Align legacy handoff rows and future inserts with the user-ready workflow.

    SQLite cannot alter a column default in place. The trigger preserves the
    invariant for existing databases whose original column default is DRAFT.
    The application does not support a separate draft handoff state.
    """
    conn.execute(
        "UPDATE handoffs SET status='READY_FOR_USER' WHERE status='DRAFT'"
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_handoffs_default_ready
        AFTER INSERT ON handoffs
        FOR EACH ROW WHEN NEW.status='DRAFT'
        BEGIN
            UPDATE handoffs SET status='READY_FOR_USER' WHERE id=NEW.id;
        END
        """
    )


SCHEMA_MIGRATIONS = {
    1: _migrate_1_to_2,
    2: _migrate_2_to_3,
}


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """Open a connection that always closes and commits or rolls back."""
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.session() as conn:
            conn.executescript(SCHEMA)
            version_row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            # Databases created before version metadata use the current schema
            # baseline and then receive all subsequent migrations.
            version = int(version_row["value"]) if version_row else 1
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    "Database schema version {} is newer than supported version {}."
                    .format(version, SCHEMA_VERSION)
                )
            while version < SCHEMA_VERSION:
                migration = SCHEMA_MIGRATIONS.get(version)
                if migration is None:
                    raise RuntimeError(
                        "No database migration is registered from schema version {}."
                        .format(version)
                    )
                migration(conn)
                version += 1
                conn.execute(
                    "INSERT INTO meta(key,value) VALUES ('schema_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(version),),
                )
            seed_members = [
                ("Founder / CEO / Product Owner", "Founder / CEO / Product Owner", "Strategy, approvals"),
                ("ChatGPT", "Technical Director / Chief Coordinator", "Architecture, planning"),
                ("Claude", "UI/UX & Product Analyst", "User experience, specifications"),
                ("Gemini", "Multimodal / Visual Reviewer", "Visual and multimodal review"),
                ("GitHub Copilot Free", "In-IDE Coding Assistant", "Coding assistance"),
                ("GitHub", "Source Control & Project Tracking", "Repositories, issues, pull requests"),
                ("DeepSeek", "Algorithm & Code Reviewer", "Algorithms and edge cases"),
                ("Grok", "Research & Market Intelligence", "Research and market intelligence"),
                ("Mistral", "Alternate Reviewer", "Independent review"),
                ("Codex", "Optional Coding Agent", "Optional coding execution"),
            ]
            conn.executemany(
                "INSERT OR IGNORE INTO members(name,role,specialties,active) "
                "SELECT ?,?,?,1 WHERE NOT EXISTS (SELECT 1 FROM members WHERE name=?)",
                [(name, role, specialties, name) for name, role, specialties in seed_members],
            )

    def integrity_check(self) -> str:
        with self.session() as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        return row[0] if row else "unknown"

    def backup(self, destination: Path) -> Path:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = self.connect()
        target = sqlite3.connect(str(destination))
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return destination


    @staticmethod
    def _validate_restore_source(path: Path) -> None:
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError("Backup file does not exist.")
        connection = sqlite3.connect(str(path))
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ValueError("Backup failed SQLite integrity_check.")
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_key_errors:
                raise ValueError("Backup contains foreign-key violations.")
            row = connection.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if row is None or int(row[0]) != SCHEMA_VERSION:
                raise ValueError("Backup schema version is missing or incompatible.")
        except sqlite3.DatabaseError as exc:
            raise ValueError("File is not a valid LUNA Control Tower database.") from exc
        finally:
            connection.close()

    def restore_from(self, backup_path: Path, safety_backup_path: Path) -> dict:
        """Restore a validated backup after preserving the current database."""
        backup_path = Path(backup_path).expanduser().resolve(strict=True)
        safety_backup_path = Path(safety_backup_path).expanduser().resolve()
        live_path = self.path.expanduser().resolve()

        if not backup_path.is_file():
            raise FileNotFoundError("Backup file does not exist.")
        if backup_path == live_path:
            raise ValueError("Cannot restore the live database onto itself.")
        if safety_backup_path in (live_path, backup_path):
            raise ValueError("Safety backup must use a separate file path.")
        if safety_backup_path.exists():
            raise FileExistsError("Safety backup already exists; refusing to overwrite it.")

        self._validate_restore_source(backup_path)
        safety_backup_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup(safety_backup_path)
        self._validate_restore_source(safety_backup_path)

        try:
            source = sqlite3.connect(str(backup_path), timeout=10)
            target = sqlite3.connect(str(live_path), timeout=10)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
            self._validate_restore_source(live_path)
        except Exception as exc:
            try:
                rollback_source = sqlite3.connect(str(safety_backup_path), timeout=10)
                rollback_target = sqlite3.connect(str(live_path), timeout=10)
                try:
                    rollback_source.backup(rollback_target)
                finally:
                    rollback_target.close()
                    rollback_source.close()
                self._validate_restore_source(live_path)
            except Exception as rollback_exc:
                raise RuntimeError(
                    "Restore failed and automatic rollback also failed. Preserve safety backup: {}".format(
                        safety_backup_path
                    )
                ) from rollback_exc
            raise RuntimeError(
                "Restore failed; the original database was restored from the safety backup: {}".format(
                    safety_backup_path
                )
            ) from exc

        return {
            "restored_from": str(backup_path),
            "safety_backup": str(safety_backup_path),
            "integrity": "ok",
        }

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
