import hashlib
import re
from pathlib import Path
from typing import Iterable, Optional

from .database import Database
from .domain import TaskState, ProviderState, DataClass, TASK_TRANSITIONS


SECRET_PATTERNS = (
    re.compile(r"(?i)\bpassword\s*[:=]"),
    re.compile(r"(?i)\bpasswd\s*[:=]"),
    re.compile(r"(?i)\bapi[_-]?key\s*[:=]"),
    re.compile(r"(?i)\bgithub[_-]?token\s*[:=]"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"(?i)\b(private|secret)[_-]?key\s*[:=]"),
)


def contains_secret(text: str) -> bool:
    if not text:
        return False
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


class ControlTowerService:
    def __init__(self, database: Database, actor: str = "Founder"):
        self.db = database
        self.actor = actor

    def _insert_audit(self, conn, operation: str, entity: str, entity_id: Optional[int],
                      result: str, detail: str = "") -> None:
        if contains_secret(detail):
            raise ValueError("Audit details must not contain credentials or secrets.")
        conn.execute(
            "INSERT INTO audit_log(actor,operation,entity,entity_id,result,detail) "
            "VALUES (?,?,?,?,?,?)",
            (self.actor, operation, entity, str(entity_id) if entity_id is not None else None,
             result, detail[:4000]),
        )

    def audit(self, operation: str, entity: str, entity_id: Optional[int], result: str,
              detail: str = "") -> None:
        with self.db.transaction() as conn:
            self._insert_audit(conn, operation, entity, entity_id, result, detail)

    def create_project(self, name: str, description: str = "", priority: str = "MEDIUM", owner_id: Optional[int] = None) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Project name is required.")
        if contains_secret(name) or contains_secret(description):
            raise ValueError("Project data must not contain credentials or secrets.")
        if priority not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ValueError("Invalid project priority.")
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO projects(name,description,priority,owner_id) VALUES (?,?,?,?)",
                (name, description.strip(), priority, owner_id),
            )
            project_id = int(cursor.lastrowid)
            self._insert_audit(conn, "CREATE", "project", project_id, "SUCCESS", "Project created.")
        return project_id

    def list_projects(self) -> list[dict]:
        conn = self.db.connect()
        try:
            return [dict(row) for row in conn.execute(
                "SELECT p.*, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id) AS task_count, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id AND t.state='DONE') AS done_count "
                "FROM projects p ORDER BY p.updated_at DESC"
            )]
        finally:
            conn.close()

    def create_task(self, project_id: int, title: str, description: str = "", assignee_id: Optional[int] = None,
                    priority: str = "MEDIUM", acceptance_criteria: str = "") -> int:
        title = title.strip()
        if not title:
            raise ValueError("Task title is required.")
        if priority not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ValueError("Invalid task priority.")
        if contains_secret(title) or contains_secret(description) or contains_secret(acceptance_criteria):
            raise ValueError("Task data must not contain credentials or secrets.")
        with self.db.transaction() as conn:
            project = conn.execute("SELECT id FROM projects WHERE id=?", (project_id,)).fetchone()
            if project is None:
                raise ValueError("Project does not exist.")
            cursor = conn.execute(
                "INSERT INTO tasks(project_id,title,description,assignee_id,priority,state,acceptance_criteria) "
                "VALUES (?,?,?,?,?,?,?)",
                (project_id, title, description.strip(), assignee_id, priority, TaskState.BACKLOG.value,
                 acceptance_criteria.strip()),
            )
            task_id = int(cursor.lastrowid)
            self._insert_audit(conn, "CREATE", "task", task_id, "SUCCESS", "Task created.")
        return task_id

    def transition_task(self, task_id: int, new_state: TaskState, reason: str = "") -> None:
        if isinstance(new_state, str):
            try:
                new_state = TaskState(new_state)
            except ValueError as exc:
                raise ValueError("Invalid task state.") from exc
        with self.db.transaction() as conn:
            row = conn.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise ValueError("Task does not exist.")
            old = TaskState(row["state"])
            if new_state not in TASK_TRANSITIONS.get(old, set()):
                raise ValueError("Transition {} -> {} is not allowed.".format(old.value, new_state.value))
            conn.execute(
                "UPDATE tasks SET state=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (new_state.value, task_id),
            )
            conn.execute(
                "INSERT INTO task_events(task_id,old_state,new_state,actor,reason) VALUES (?,?,?,?,?)",
                (task_id, old.value, new_state.value, self.actor, reason[:2000]),
            )
            self._insert_audit(
                conn, "TRANSITION", "task", task_id, "SUCCESS",
                "{} -> {}".format(old.value, new_state.value),
            )

    def list_tasks(self, project_id: Optional[int] = None, state: Optional[str] = None) -> list[dict]:
        clauses = []
        params = []
        if project_id is not None:
            clauses.append("t.project_id=?")
            params.append(project_id)
        if state:
            clauses.append("t.state=?")
            params.append(state)
        sql = (
            "SELECT t.*, p.name AS project_name, m.name AS assignee_name "
            "FROM tasks t JOIN projects p ON p.id=t.project_id "
            "LEFT JOIN members m ON m.id=t.assignee_id"
        )
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY t.updated_at DESC"
        with self.db.session() as conn:
            return [dict(row) for row in conn.execute(sql, params)]

    def list_members(self) -> list[dict]:
        with self.db.session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT m.*, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.assignee_id=m.id AND t.state!='DONE') AS active_tasks "
                "FROM members m ORDER BY m.name"
            )]

    def register_provider(self, name: str, service_type: str, official_url: str = "", role: str = "") -> int:
        name = name.strip()
        if not name or not service_type.strip():
            raise ValueError("Provider name and service type are required.")
        if official_url and not re.match(r"^https://", official_url.strip(), re.I):
            raise ValueError("Only HTTPS official provider URLs are accepted.")
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO providers(name,service_type,official_url,role,state,eligible,enabled) "
                "VALUES (?,?,?,?,?,?,?)",
                (name, service_type.strip(), official_url.strip(), role.strip(),
                 ProviderState.UNVERIFIED.value, 0, 0),
            )
            provider_id = int(cursor.lastrowid)
            self._insert_audit(
                conn, "REGISTER", "provider", provider_id, "SUCCESS",
                "Provider registered as unverified.",
            )
        return provider_id

    def set_provider_enabled(self, provider_id: int, enabled: bool) -> None:
        with self.db.transaction() as conn:
            provider = conn.execute(
                "SELECT eligible,state FROM providers WHERE id=?", (provider_id,)
            ).fetchone()
            if provider is None:
                raise ValueError("Provider does not exist.")
            if enabled and (provider["eligible"] != 1 or provider["state"] not in {
                ProviderState.CONFIRMED.value, ProviderState.AVAILABLE.value, ProviderState.LOW.value
            }):
                raise ValueError("Provider cannot be enabled until eligibility and quota are verified.")
            conn.execute(
                "UPDATE providers SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (1 if enabled else 0, provider_id),
            )
            self._insert_audit(
                conn, "SET_ENABLED", "provider", provider_id, "SUCCESS",
                "Enabled" if enabled else "Disabled",
            )

    def list_providers(self) -> list[dict]:
        with self.db.session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM providers ORDER BY name"
            )]

    def create_handoff(self, task_id: Optional[int], provider_id: int, objective: str,
                       request_type: str, data_class: str, prompt: str) -> int:
        objective = objective.strip()
        prompt = prompt.strip()
        if not objective or not prompt:
            raise ValueError("Objective and prompt are required.")
        try:
            classification = DataClass(data_class)
        except ValueError as exc:
            raise ValueError("Invalid data classification.") from exc
        if classification in {DataClass.CONFIDENTIAL, DataClass.SECRET}:
            raise ValueError("CONFIDENTIAL and SECRET data cannot be sent externally.")
        if contains_secret(prompt) or contains_secret(objective):
            raise ValueError("Secret or credential patterns are forbidden in handoffs.")
        with self.db.transaction() as conn:
            provider = conn.execute(
                "SELECT enabled FROM providers WHERE id=?", (provider_id,)
            ).fetchone()
            if provider is None:
                raise ValueError("Provider does not exist.")
            if provider["enabled"] != 1:
                raise ValueError("Provider must be explicitly enabled before a handoff.")
            if task_id is not None:
                task = conn.execute("SELECT id FROM tasks WHERE id=?", (task_id,)).fetchone()
                if task is None:
                    raise ValueError("Task does not exist.")
            digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            cursor = conn.execute(
                "INSERT INTO handoffs(task_id,provider_id,objective,request_type,data_class,prompt,prompt_sha256,status) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (task_id, provider_id, objective, request_type.strip(), classification.value,
                 prompt, digest, "READY_FOR_USER"),
            )
            handoff_id = int(cursor.lastrowid)
            self._insert_audit(
                conn, "CREATE_HANDOFF", "handoff", handoff_id, "SUCCESS",
                "Prepared for browser-assisted human delivery.",
            )
        return handoff_id

    def save_handoff_response(self, handoff_id: int, response: str) -> None:
        response = response.strip()
        if not response:
            raise ValueError("Response cannot be empty.")
        if contains_secret(response):
            raise ValueError("Response must not contain credentials or secrets.")
        with self.db.transaction() as conn:
            row = conn.execute("SELECT id,status FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if row is None:
                raise ValueError("Handoff does not exist.")
            if row["status"] == "RESPONSE_CAPTURED":
                raise ValueError("A response has already been captured for this handoff.")
            conn.execute(
                "UPDATE handoffs SET response=?,status='RESPONSE_CAPTURED' WHERE id=?",
                (response, handoff_id),
            )
            self._insert_audit(
                conn, "CAPTURE_RESPONSE", "handoff", handoff_id, "SUCCESS",
                "Human-captured response saved.",
            )

    def create_review(self, task_id: Optional[int], handoff_id: Optional[int], reviewer_id: Optional[int],
                      summary: str) -> int:
        if not summary.strip():
            raise ValueError("Review summary is required.")
        if contains_secret(summary):
            raise ValueError("Review summary must not contain secrets.")
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO reviews(task_id,handoff_id,reviewer_id,status,summary) VALUES (?,?,?,?,?)",
                (task_id, handoff_id, reviewer_id, "PENDING", summary.strip()),
            )
            review_id = int(cursor.lastrowid)
            self._insert_audit(
                conn, "CREATE_REVIEW", "review", review_id, "SUCCESS", "Review created."
            )
        return review_id

    def resolve_review(self, review_id: int, status: str, reason: str = "") -> None:
        if status not in {"APPROVED", "CHANGES_REQUESTED", "REJECTED"}:
            raise ValueError("Invalid review status.")
        if contains_secret(reason):
            raise ValueError("Review reason must not contain secrets.")
        with self.db.transaction() as conn:
            row = conn.execute("SELECT id,status FROM reviews WHERE id=?", (review_id,)).fetchone()
            if row is None:
                raise ValueError("Review does not exist.")
            if row["status"] != "PENDING":
                raise ValueError("This review has already been resolved.")
            conn.execute(
                "UPDATE reviews SET status=?,reason=?,resolved_at=CURRENT_TIMESTAMP WHERE id=?",
                (status, reason.strip(), review_id),
            )
            self._insert_audit(conn, "RESOLVE_REVIEW", "review", review_id, "SUCCESS", status)

    def record_usage(self, provider_id: int, usage_type: str, amount: float, unit: str, period: str) -> int:
        if amount < 0:
            raise ValueError("Usage amount cannot be negative.")
        if usage_type not in {"TEXT", "VOICE", "IMAGE", "REQUEST"}:
            raise ValueError("Invalid usage type.")
        unit = unit.strip()
        period = period.strip().upper()
        if (
            not unit or len(unit) > 24 or not unit[0].isalpha()
            or not all(char.isalnum() or char in "_/-" for char in unit)
        ):
            raise ValueError("Usage unit must be a short label using letters, numbers, /, _ or -.")
        if not re.fullmatch(r"(?:[0-9]{4}|[0-9]{4}-(?:0[1-9]|1[0-2])|[0-9]{4}-Q[1-4])", period):
            raise ValueError("Usage period must use YYYY, YYYY-MM or YYYY-Qn format.")
        with self.db.transaction() as conn:
            provider = conn.execute("SELECT id FROM providers WHERE id=?", (provider_id,)).fetchone()
            if provider is None:
                raise ValueError("Provider does not exist.")
            cursor = conn.execute(
                "INSERT INTO usage(provider_id,usage_type,amount,unit,period,recorded_by) "
                "VALUES (?,?,?,?,?,?)",
                (provider_id, usage_type, amount, unit.strip(), period.strip(), self.actor),
            )
            usage_id = int(cursor.lastrowid)
            self._insert_audit(
                conn, "RECORD_USAGE", "usage", usage_id, "SUCCESS", "Usage recorded manually."
            )
        return usage_id

    def record_approval(self, scope: str, action: str, reason: str, approved: bool) -> int:
        scope = scope.strip()
        action = action.strip()
        reason = reason.strip()
        valid_scopes = {"MERGE", "DELETE", "PERMISSIONS", "SECURITY", "EXTERNAL_SERVICE", "EXPENSES"}
        if scope not in valid_scopes:
            raise ValueError("Invalid approval scope.")
        if not action or not reason:
            raise ValueError("Approval action and reason are required.")
        if contains_secret(reason) or contains_secret(action):
            raise ValueError("Approval details must not contain secrets.")
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO approvals(scope,action,actor,reason,approved) "
                "VALUES (?,?,?,?,?)",
                (scope, action, self.actor, reason, 1 if approved else 0),
            )
            approval_id = int(cursor.lastrowid)
            self._insert_audit(
                conn, "APPROVAL" if approved else "REJECTION", "approval",
                approval_id, "SUCCESS", "{}: {}".format(scope, action),
            )
        return approval_id

    def list_approvals(self) -> list[dict]:
        conn = self.db.connect()
        try:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM approvals ORDER BY created_at DESC"
            )]
        finally:
            conn.close()

    def dashboard(self) -> dict:
        with self.db.session() as conn:
            def scalar(sql: str) -> int:
                row = conn.execute(sql).fetchone()
                return int(row[0] if row else 0)
            return {
                "projects": scalar("SELECT COUNT(*) FROM projects WHERE status!='ARCHIVED'"),
                "active_tasks": scalar("SELECT COUNT(*) FROM tasks WHERE state!='DONE' AND state!='CANCELLED'"),
                # No due_at column exists yet; None means "not tracked", not zero.
                "overdue_tasks": None,
                "in_review": scalar("SELECT COUNT(*) FROM tasks WHERE state='IN_REVIEW'"),
                "completed_tasks": scalar("SELECT COUNT(*) FROM tasks WHERE state='DONE'"),
                "blocked_tasks": scalar("SELECT COUNT(*) FROM tasks WHERE state='BLOCKED'"),
                "members": scalar("SELECT COUNT(*) FROM members WHERE active=1"),
                "pending_handoffs": scalar("SELECT COUNT(*) FROM handoffs WHERE status='READY_FOR_USER'"),
                "pending_reviews": scalar("SELECT COUNT(*) FROM reviews WHERE status='PENDING'"),
                "pending_approvals": scalar("SELECT COUNT(*) FROM approvals WHERE approved=0"),
                "providers": scalar("SELECT COUNT(*) FROM providers"),
                "enabled_providers": scalar("SELECT COUNT(*) FROM providers WHERE enabled=1"),
            }

    def audit_rows(self, limit: int = 100) -> list[dict]:
        limit = max(1, min(limit, 500))
        with self.db.session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM audit_log ORDER BY created_at DESC,id DESC LIMIT ?", (limit,)
            )]
