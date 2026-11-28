"""Central permission broker: classify -> preview -> approve/deny -> audit -> optional undo."""
from __future__ import annotations
import itertools, json, threading, time
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional

from .events import EventBus

# Actions that always need explicit approval (from the project brief).
APPROVAL_REQUIRED = {
    "send_email", "send_message", "payment", "purchase", "publish", "delete_data",
    "upload_file", "share_file", "install_software", "change_security_setting",
    "change_system_permission", "admin_operation", "form_submit_external",
}
# Never allowed, not even with user approval: credentials are never handled by automation.
FORBIDDEN = {"type_password", "read_password", "store_credential"}
AUTO_ALLOWED = {"read_file", "list_dir", "read_screen_text", "open_app", "navigate", "read_page",
                "search_web", "create_file_in_workspace"}


@dataclass
class ActionRequest:
    action_type: str
    description: str
    preview: str = ""                 # what will happen, shown before approval
    targets: List[str] = field(default_factory=list)
    reversible: bool = False
    id: int = 0


@dataclass
class Decision:
    allowed: bool
    reason: str
    approved_by: str = "policy"       # policy | user | timeout


def classify(action_type: str) -> str:
    """-> 'forbidden' | 'approval' | 'auto'. Unknown types fail closed to 'approval'."""
    if action_type in FORBIDDEN:
        return "forbidden"
    if action_type in AUTO_ALLOWED:
        return "auto"
    return "approval"


class PermissionBroker:
    """`approver(request) -> bool | None` is supplied by the UI layer. None or an exception = deny."""

    def __init__(self, bus: Optional[EventBus] = None,
                 approver: Optional[Callable[[ActionRequest], Optional[bool]]] = None,
                 audit_path: Optional[str] = None):
        self._bus, self._approver, self._audit_path = bus, approver, audit_path
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self.audit: List[Dict[str, Any]] = []
        self._undo: Dict[int, Callable[[], None]] = {}

    def set_approver(self, approver: Callable[[ActionRequest], Optional[bool]]) -> None:
        self._approver = approver

    def _log(self, req: ActionRequest, dec: Decision) -> None:
        rec = {"ts": time.time(), "request": asdict(req), "allowed": dec.allowed,
               "reason": dec.reason, "approved_by": dec.approved_by}
        with self._lock:
            self.audit.append(rec)
            if self._audit_path:
                with open(self._audit_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def request(self, req: ActionRequest) -> Decision:
        req.id = next(self._ids)
        kind = classify(req.action_type)
        if kind == "forbidden":
            dec = Decision(False, "credentials are never handled by automation")
        elif kind == "auto":
            dec = Decision(True, "low-impact action")
        else:
            if self._bus:
                self._bus.publish("permission.requested", id=req.id, action_type=req.action_type,
                                  description=req.description, preview=req.preview,
                                  targets=req.targets, reversible=req.reversible)
            if self._approver is None:
                dec = Decision(False, "no approver available", "policy")
            else:
                try:
                    ans = self._approver(req)
                except Exception:  # noqa: BLE001
                    ans = None
                if ans is True:
                    dec = Decision(True, "approved by user", "user")
                elif ans is False:
                    dec = Decision(False, "denied by user", "user")
                else:
                    dec = Decision(False, "no answer (treated as deny)", "timeout")
        self._log(req, dec)
        if self._bus:
            self._bus.publish("permission.resolved", id=req.id, allowed=dec.allowed,
                              reason=dec.reason, approved_by=dec.approved_by)
        return dec

    # -- rollback registry ---------------------------------------------------
    def register_undo(self, request_id: int, undo: Callable[[], None]) -> None:
        self._undo[request_id] = undo

    def undo(self, request_id: int) -> bool:
        fn = self._undo.pop(request_id, None)
        if fn is None:
            return False
        fn()
        with self._lock:
            self.audit.append({"ts": time.time(), "undo_of": request_id})
        return True
