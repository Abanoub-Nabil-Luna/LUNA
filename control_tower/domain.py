from dataclasses import dataclass
from enum import Enum
from typing import Optional


class TaskState(str, Enum):
    BACKLOG = "BACKLOG"
    READY = "READY"
    IN_PROGRESS = "IN_PROGRESS"
    IN_REVIEW = "IN_REVIEW"
    BLOCKED = "BLOCKED"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


TASK_TRANSITIONS = {
    TaskState.BACKLOG: {TaskState.READY, TaskState.CANCELLED},
    TaskState.READY: {TaskState.IN_PROGRESS, TaskState.BACKLOG, TaskState.CANCELLED},
    TaskState.IN_PROGRESS: {TaskState.IN_REVIEW, TaskState.BLOCKED, TaskState.CANCELLED},
    TaskState.IN_REVIEW: {TaskState.IN_PROGRESS, TaskState.DONE, TaskState.BLOCKED, TaskState.CANCELLED},
    TaskState.BLOCKED: {TaskState.IN_PROGRESS, TaskState.CANCELLED},
    TaskState.DONE: set(),
    TaskState.CANCELLED: set(),
}


class ProviderState(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    CONFIRMED = "CONFIRMED"
    AVAILABLE = "AVAILABLE"
    LOW = "LOW"
    EXHAUSTED = "EXHAUSTED"
    COOLDOWN = "COOLDOWN"


class DataClass(str, Enum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    SECRET = "SECRET"


class ReviewStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class Project:
    id: Optional[int]
    name: str
    description: str
    priority: str
    owner_id: Optional[int]
    status: str = "ACTIVE"


@dataclass(frozen=True)
class Task:
    id: Optional[int]
    project_id: int
    title: str
    description: str
    assignee_id: Optional[int]
    priority: str
    state: TaskState
    acceptance_criteria: str = ""

