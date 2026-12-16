"""Local secret-pattern detection shared by memory persistence guards."""
from __future__ import annotations

import re

SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|passwd|secret|client[_ -]?secret)"
    r"\s*[:=]\s*['\"]?[^\s'\"]{8,}"
)
_PATTERNS = (
    re.compile(r"(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,})\b"),
    re.compile(r"(?i)\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)\b(?:كلمة\s*(?:المرور|السر)|مفتاح\s*api|رمز\s*الدخول)\b"),
    SECRET_ASSIGNMENT_PATTERN,
)


def detect(text: str) -> list[str]:
    value = str(text or "")
    return [pattern.pattern for pattern in _PATTERNS if pattern.search(value)]
