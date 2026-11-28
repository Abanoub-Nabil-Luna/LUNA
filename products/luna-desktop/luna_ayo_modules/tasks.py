"""Task state machine. A step MUST have a verify() check: success is never assumed."""
from __future__ import annotations
import itertools, logging, threading, time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .events import EventBus
from .permissions import ActionRequest, PermissionBroker, classify

STATES = ("queued", "running", "needs_permission", "paused", "done", "failed", "cancelled")
log = logging.getLogger("luna.tasks")
_ids = itertools.count(1)


class StepContext:
    def __init__(self, cancel: threading.Event):
        self._cancel = cancel
        self.results: Dict[str, Any] = {}

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()


@dataclass
class Step:
    name: str
    run: Callable[[StepContext], Any]
    verify: Callable[[Any], bool]                    # required
    action_type: str = "open_app"                    # used for the permission check
    preview: str = ""
    undo: Optional[Callable[[Any], None]] = None
    retries: int = 0
    depends_on: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not callable(self.verify):
            raise ValueError(f"step {self.name!r} needs a verify() callable")


@dataclass
class Task:
    goal: str
    steps: List[Step]
    rollback_on_failure: bool = True
    id: int = field(default_factory=lambda: next(_ids))
    state: str = "queued"
    error: str = ""
    verified: bool = False
    completed: List[str] = field(default_factory=list)


def _order(steps: List[Step]) -> List[Step]:
    by = {s.name: s for s in steps}
    if len(by) != len(steps):
        raise ValueError("duplicate step names")
    out, seen, stack = [], set(), set()

    def visit(s: Step) -> None:
        if s.name in seen:
            return
        if s.name in stack:
            raise ValueError("dependency cycle at " + s.name)
        stack.add(s.name)
        for d in s.depends_on:
            if d not in by:
                raise ValueError(f"unknown dependency {d!r}")
            visit(by[d])
        stack.discard(s.name)
        seen.add(s.name)
        out.append(s)
    for s in steps:
        visit(s)
    return out


class TaskRunner:
    def __init__(self, bus: Optional[EventBus] = None, broker: Optional[PermissionBroker] = None):
        self.bus, self.broker = bus, broker
        self._cancel: Dict[int, threading.Event] = {}
        self._resume: Dict[int, threading.Event] = {}
        self._threads: Dict[int, threading.Thread] = {}

    def _set(self, t: Task, state: str, error: str = "") -> None:
        t.state, t.error = state, error or t.error
        if self.bus:
            self.bus.publish("task.state", id=t.id, goal=t.goal, state=state, error=t.error,
                             verified=t.verified)

    def cancel(self, task_id: int) -> None:
        if task_id in self._cancel:
            self._cancel[task_id].set()
            self._resume[task_id].set()  # wake a paused task so it can stop

    def pause(self, task_id: int) -> None:
        if task_id in self._resume:
            self._resume[task_id].clear()

    def resume(self, task_id: int) -> None:
        if task_id in self._resume:
            self._resume[task_id].set()

    def start(self, task: Task) -> threading.Thread:
        """Prepare events first so cancel() works immediately, then run in a thread."""
        self._prepare(task)
        th = threading.Thread(target=self._run, args=(task,), daemon=True)
        self._threads[task.id] = th
        th.start()
        return th

    def run(self, task: Task) -> Task:
        self._prepare(task)
        return self._run(task)

    def _prepare(self, task: Task) -> None:
        self._cancel[task.id] = threading.Event()
        r = threading.Event()
        r.set()
        self._resume[task.id] = r

    def _rollback(self, task: Task, done: List[tuple]) -> None:
        for step, result in reversed(done):
            if step.undo:
                try:
                    step.undo(result)
                except Exception:  # noqa: BLE001
                    log.exception("rollback failed for step %r of task %s", step.name, task.id)

    def _run(self, task: Task) -> Task:
        cancel, resume = self._cancel[task.id], self._resume[task.id]
        ctx = StepContext(cancel)
        try:
            ordered = _order(task.steps)
        except ValueError as exc:
            self._set(task, "failed", str(exc))
            return task
        self._set(task, "running")
        done: List[tuple] = []
        total = len(ordered)
        for i, step in enumerate(ordered, 1):
            if not resume.is_set():
                self._set(task, "paused")
                resume.wait()
                if not cancel.is_set():
                    self._set(task, "running")
            if cancel.is_set():
                if task.rollback_on_failure:
                    self._rollback(task, done)
                self._set(task, "cancelled")
                return task
            if self.broker and classify(step.action_type) != "auto":
                self._set(task, "needs_permission")
                dec = self.broker.request(ActionRequest(step.action_type, step.name, step.preview,
                                                        reversible=step.undo is not None))
                if not dec.allowed:
                    if task.rollback_on_failure:
                        self._rollback(task, done)
                    self._set(task, "failed", f"permission denied at step {step.name!r}: {dec.reason}")
                    return task
                self._set(task, "running")
            ok, result, err = False, None, ""
            for attempt in range(step.retries + 1):
                try:
                    result = step.run(ctx)
                    ok = bool(step.verify(result))
                    err = "" if ok else "verification failed"
                except Exception as exc:  # noqa: BLE001
                    ok, err = False, f"{type(exc).__name__}: {exc}"
                if ok or cancel.is_set():
                    break
            if cancel.is_set() and not ok:
                if task.rollback_on_failure:
                    self._rollback(task, done)
                self._set(task, "cancelled")
                return task
            if not ok:
                if task.rollback_on_failure:
                    self._rollback(task, done)
                self._set(task, "failed", f"step {step.name!r}: {err}")
                return task
            ctx.results[step.name] = result
            done.append((step, result))
            task.completed.append(step.name)
            if self.bus:
                self.bus.publish("task.step", id=task.id, step=step.name, verified=True)
                self.bus.publish("task.progress", id=task.id, done=i, total=total)
        if cancel.is_set():  # cancel requested during the final step: never report done
            if task.rollback_on_failure:
                self._rollback(task, done)
            self._set(task, "cancelled")
            return task
        task.verified = True
        self._set(task, "done")
        return task
