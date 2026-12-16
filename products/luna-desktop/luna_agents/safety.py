"""Local safe parsing and credential redaction for specialist agents."""
from __future__ import annotations

import json
import re
from typing import Any

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.I | re.S,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[-_]?key|access[-_]?token|refresh[-_]?token|token|secret|password|passwd|"
    r"authorization|cookie|session|client[-_]?secret|private[-_]?key)\b"
    r"(\s*[:=]\s*)(?:\"([^\"\r\n]*)\"|'([^'\r\n]*)'|([^\s,;&\"']+))"
)
_TOKEN_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}"),
)
_SCHEME_CREDENTIAL = re.compile(r"(?i)\\b(Bearer|Basic)\\s+[A-Za-z0-9._~+/=-]+")
_URL_USERINFO = re.compile(r"(?i)\\b(https?://)[^\\s/@:]+:[^\\s/@]+@")


def sanitize_log_text(value: object, max_chars: int = 100_000) -> str:
    text = str(value or "")
    text = _PRIVATE_KEY.sub("[redacted private key]", text)
    text = _SCHEME_CREDENTIAL.sub(lambda match: match.group(1) + " [redacted]", text)
    text = _SECRET_ASSIGNMENT.sub(
        lambda match: match.group(1) + match.group(2) + "[redacted]", text
    )
    text = _URL_USERINFO.sub(r"\1[redacted]@", text)
    for pattern in _TOKEN_PATTERNS:
        text = pattern.sub("[redacted token]", text)
    return text[:max(0, int(max_chars))]


def parse_json(value: object) -> Any:
    """Parse a JSON object from a model response without evaluating content."""
    text = str(value or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^\`\`\`(?:json)?\s*|\s*\`\`\`$", "", text, flags=re.I)
    try:
        parsed = json.loads(text)
        return parsed
    except (TypeError, ValueError, json.JSONDecodeError):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start:end + 1])
            return parsed
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
