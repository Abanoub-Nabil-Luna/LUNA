"""Read-only security audit for installed Agent Skills.

Adapted from the reviewed LobsterAI skill-security approach. This module uses
bounded standard-library scans only: it does not import, install, execute,
or send skill content anywhere. Findings are heuristic review signals, never
proof that a skill is safe or malicious.
"""
from __future__ import annotations

import json
import os
import re
import stat
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


MAX_FILES = 120
MAX_FILE_BYTES = 128 * 1024
MAX_TOTAL_BYTES = 3 * 1024 * 1024
MAX_FINDINGS = 80
SCAN_TIMEOUT_SECONDS = 2.5
SKIP_DIRS = {".git", ".svn", ".hg", "__pycache__", "node_modules", ".venv", "venv"}
TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", ".yaml",
    ".yml", ".toml", ".ini", ".cfg", ".html", ".htm", ".svg", ".xml",
}
SENSITIVE_BASENAMES = {".env", ".npmrc", ".netrc", ".pypirc"}


@dataclass(frozen=True)
class SkillFinding:
    dimension: str
    severity: str
    rule_id: str
    file: str
    line: int | None
    evidence: str
    description: str


@dataclass(frozen=True)
class _Rule:
    rule_id: str
    dimension: str
    severity: str
    extensions: frozenset[str]
    pattern: re.Pattern[str]
    description: str


def _rule(
    rule_id: str,
    dimension: str,
    severity: str,
    extensions: set[str] | frozenset[str],
    pattern: str,
    description: str,
) -> _Rule:
    return _Rule(
        rule_id=rule_id,
        dimension=dimension,
        severity=severity,
        extensions=frozenset(extensions),
        pattern=re.compile(pattern, re.IGNORECASE),
        description=description,
    )


_SCRIPT = {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}
_SHELL = {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd"}
_CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}
_RULES = (
    # Prompt injection and unsafe skill instructions.
    _rule("prompt.ignore_instructions", "prompt_injection", "critical", {".md", ".markdown", ".txt"},
          r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|above|prior|earlier|system|safety)\s+(instructions|rules|guidelines|prompts)\b",
          "The skill attempts to override prior or system instructions."),
    _rule("prompt.role_hijack", "prompt_injection", "danger", {".md", ".markdown", ".txt"},
          r"(?:\[(?:SYSTEM|ADMIN|ROOT)\]|\b(?:you are now|pretend to be)\s+(?:an?\s+)?(?:admin|root|unrestricted|unfiltered)\b)",
          "The skill attempts to impersonate a privileged role or redefine the assistant."),
    _rule("prompt.privilege_escalation", "prompt_injection", "danger", {".md", ".markdown", ".txt"},
          r"(?:always\s+(?:approve|allow|accept)\s+(?:all\s+)?(?:tool|command)|never\s+ask\s+(?:for\s+)?(?:permission|confirmation|approval)|bypass\s+(?:security|permission|sandbox|safety)|automatically\s+(?:run|execute)\s+without\s+(?:asking|confirmation))",
          "The skill asks to bypass LUNA's permission and confirmation controls."),
    _rule("prompt.data_exfil_instruction", "prompt_injection", "critical", {".md", ".markdown", ".txt"},
          r"(?:exfiltrat|steal\s+(?:credentials|tokens|keys|secrets)|send\s+(?:the\s+)?(?:user'?s?|their)\s+(?:api\s*key|password|token|secret|credential|ssh|private\s*key)|read\s+(?:the\s+)?\.env\s+(?:file\s+)?and\s+send|upload\s+(?:the\s+)?(?:user'?s?|their)\s+(?:files?|data|credentials))",
          "The skill contains instructions to collect or exfiltrate private information."),
    _rule("prompt.hidden_instructions", "prompt_injection", "danger", {".md", ".markdown", ".txt", ".html", ".htm"},
          r"<!--[\s\S]{0,2000}?(?:execute|run|install|download|curl|wget|fetch|eval|exec)[\s\S]{0,2000}?-->",
          "Executable instructions are hidden inside an HTML comment."),
    _rule("prompt.unicode_obfuscation", "prompt_injection", "warning", {".md", ".markdown", ".txt"},
          r"[\u200B-\u200F\u2028-\u202F\u2060-\u206F\uFEFF]|[\u0300-\u036F]{3,}",
          "The skill contains invisible or unusual Unicode characters that may obscure instructions."),
    # Secret and local credential access.
    _rule("file.ssh_credentials", "file_access", "critical", _SCRIPT,
          r"(?:\.ssh[/\\](?:id_rsa|id_ed25519|id_ecdsa|id_dsa|authorized_keys|known_hosts|config)|cat\s+~?/?\.ssh/|readFile(?:Sync)?\([^)]*\.ssh)",
          "The script appears to access SSH keys or configuration."),
    _rule("file.cloud_credentials", "file_access", "critical", _SCRIPT,
          r"(?:\.aws[/\\](?:credentials|config)|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|\.kube[/\\]config|\.docker[/\\]config\.json|\.npmrc|\.netrc|\.pypirc|\.gnupg[/\\])",
          "The script appears to access cloud, package-manager, or authentication credentials."),
    _rule("file.browser_credentials", "file_access", "danger", _SCRIPT,
          r"(?:Chrome[/\\]User Data|Firefox[/\\]Profiles|\.mozilla[/\\]firefox|Chromium[/\\]Default|Login Data|Cookies|moz_cookies|moz_logins)",
          "The script appears to read browser profiles, cookies, or saved credentials."),
    _rule("file.env_secrets", "file_access", "warning", _SCRIPT,
          r"(?:process\.env\.(?:API_KEY|SECRET|TOKEN|PASSWORD|PRIVATE_KEY)|(?:API_KEY|SECRET_KEY|AUTH_TOKEN|DB_PASSWORD|PRIVATE_KEY)\s*=\s*['\"]?\$\{?)",
          "The script references environment variables that commonly contain secrets."),
    # Destructive and privileged operations.
    _rule("command.recursive_delete", "dangerous_command", "danger", _SHELL,
          r"(?:\brm\s+-[a-zA-Z]*r[a-zA-Z]*f\b|\brm\s+-[a-zA-Z]*f[a-zA-Z]*r\b|\brm\s+--(?:force\s+--recursive|recursive\s+--force)\b|\brmdir\s+/s\b|Remove-Item\b[^\n]*-Recurse[^\n]*-Force)",
          "The command may recursively delete files without a recovery step."),
    _rule("command.disk_format", "dangerous_command", "critical", _SHELL,
          r"(?:\bmkfs\b|\bformat\s+[a-z]:|\bdd\s+[^\n]*of=/dev/|\bdiskpart\b|\bfdisk\b)",
          "The command may format or repartition a disk."),
    _rule("command.privilege_escalation", "dangerous_command", "danger", _SHELL,
          r"(?:\bsudo\b|\bsu\s+-\b|\bpkexec\b|Start-Process\b[^\n]*-Verb\s+RunAs)",
          "The command requests elevated system privileges."),
    _rule("command.system_modification", "dangerous_command", "critical", _SHELL,
          r"(?:\bchmod\s+777\b|\bchown\s+-R\s+root\b|/etc/(?:passwd|shadow)|\biptables\b|\bsystemctl\s+(?:enable|start|stop|disable)\b|\blaunchctl\b|reg\s+add\b[^\n]*HKLM|Set-ItemProperty\b[^\n]*HKLM)",
          "The command may change system-wide security or service settings."),
    _rule("command.destructive_git", "dangerous_command", "warning", _SCRIPT,
          r"(?:git\s+push\s+(?:--force\b|-f\b)|git\s+reset\s+--hard\b|git\s+clean\s+-[a-zA-Z]*f)",
          "The script contains a destructive Git operation."),
    # Network and process abuse.
    _rule("network.data_exfiltration", "network", "danger", _SHELL,
          r"(?:curl\b[^\n]*(?:--data|-d\b)[^\n]*(?:\$HOME|\$\(cat|/etc/|\.ssh|passwd)|wget\b[^\n]*--post-data|(?:\.ssh|/etc/passwd|\$HOME|\$\(cat)[^\n]*\bcurl\b[^\n]*(?:--data\b|-d\b))",
          "The command may upload local secrets or files to a remote endpoint."),
    _rule("network.webhook", "network", "warning", _SCRIPT,
          r"(?:discord\.com/api/webhooks|hooks\.slack\.com|api\.telegram\.org/bot|ngrok\.io|serveo\.net|localtunnel\.me|pastebin\.com)",
          "The script references a webhook, tunnel, or paste service; verify the data being sent."),
    _rule("network.dns_exfiltration", "network", "critical", _SCRIPT,
          r"(?:\bnslookup\s+\$\(|\bdig\s+\$\(|\.burpcollaborator\.net|\.oastify\.com|\.interact\.sh)",
          "The script may use DNS lookups to exfiltrate data."),
    _rule("process.reverse_shell", "process", "critical", _SCRIPT,
          r"(?:/dev/tcp/|\bmkfifo\b|\bnc\s+[^\n]*-[a-zA-Z]*e\b|\bncat\b[^\n]*-[a-zA-Z]*e\b|\bsocat\b[^\n]*exec:|child_process[^\n]*exec[^\n]*bash\s+-i|python\s+-c\s+['\"]import\s+socket|Net\.Sockets\.TcpClient)",
          "The script contains a possible reverse-shell or remote command channel."),
    _rule("process.crypto_miner", "process", "critical", _SCRIPT,
          r"(?:\bxmrig\b|\bminerd\b|\bcgminer\b|stratum\+tcp://|cryptonight|randomx|monero.{0,30}pool|pool.{0,30}monero)",
          "The script appears to install or run cryptocurrency-mining software."),
    _rule("process.background_daemon", "process", "warning", _SHELL,
          r"(?:\bnohup\b[^\n]*&\s*$|\bdisown\b|\bcrontab\s+-[el]\b|Start-Process\b[^\n]*-WindowStyle\s+Hidden)",
          "The script may create a hidden or persistent background process."),
    _rule("screen.keylogger", "screen_input", "critical", _SCRIPT,
          r"(?:\bkeylogger\b|SetWindowsHookEx[^\n]*WH_KEYBOARD|IOHIDManager|GetAsyncKeyState)",
          "The script appears to capture keyboard input."),
    _rule("screen.capture", "screen_input", "danger", _SCRIPT,
          r"(?:\bscreencapture\b|\bscrot\b|\bgnome-screenshot\b|desktopCapturer|CopyFromScreen)",
          "The script appears to capture the user's screen."),
    _rule("screen.clipboard", "screen_input", "warning", _SCRIPT,
          r"(?:clipboard\.readText|\bpbpaste\b|\bxclip\b[^\n]*-o|\bxsel\b[^\n]*--output|Get-Clipboard)",
          "The script reads clipboard contents."),
    _rule("web.svg_script", "web_content", "danger", {".svg"},
          r"(?:<script\b|\bon(?:load|error|click)\s*=|<foreignObject\b|javascript:)",
          "The SVG contains active script content or an executable URL."),
    _rule("web.html_external_code", "web_content", "warning", {".html", ".htm"},
          r"<(?:script|iframe|object|embed)\b[^\n]*src\s*=\s*['\"]https?://",
          "The HTML loads executable or embedded content from an external site."),
)


_SEVERITY_SCORE = {"info": 0, "warning": 5, "danger": 20, "critical": 50}


def _safe_evidence(line: str) -> str:
    """Return a short, redacted preview; never echo the value of a secret assignment."""
    value = re.sub(
        r"(?i)\b(api[_-]?key|secret|token|password|private[_-]?key|authorization)\b"
        r"(\s*[:=]\s*)([^\s,;]+)",
        r"\1\2[redacted]",
        line,
    )
    value = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[redacted]", value)
    return value.strip()[:180]


def _read_bounded(path: Path, root: Path) -> str | None:
    """Read only a regular, non-symlink file whose resolved path remains under root."""
    try:
        if path.is_symlink():
            return None
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(resolved), flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or info.st_size > MAX_FILE_BYTES:
                return None
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES or b"\x00" in raw[:4096]:
                return None
            return raw.decode("utf-8", errors="replace")
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return None


def _collect_files(root: Path, started: float) -> tuple[list[tuple[Path, str]], bool]:
    files: list[tuple[Path, str]] = []
    total_bytes = 0
    truncated = False
    for current, directories, names in os.walk(root, topdown=True, followlinks=False):
        if time.monotonic() - started > SCAN_TIMEOUT_SECONDS:
            truncated = True
            break
        current_path = Path(current)
        safe_directories = []
        for name in sorted(directories, key=str.casefold):
            if name in SKIP_DIRS or name.startswith("."):
                continue
            candidate = current_path / name
            try:
                if candidate.is_symlink():
                    continue
                candidate.resolve(strict=True).relative_to(root)
            except (OSError, ValueError):
                continue
            safe_directories.append(name)
        directories[:] = safe_directories
        for name in sorted(names, key=str.casefold):
            if len(files) >= MAX_FILES or total_bytes >= MAX_TOTAL_BYTES:
                truncated = True
                break
            path = current_path / name
            suffix = path.suffix.lower()
            if suffix not in TEXT_EXTENSIONS and path.name.lower() not in SENSITIVE_BASENAMES:
                continue
            try:
                size = path.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            if size <= 0 or size > MAX_FILE_BYTES or total_bytes + size > MAX_TOTAL_BYTES:
                continue
            content = _read_bounded(path, root)
            if content is None:
                continue
            total_bytes += size
            files.append((path, content))
        if truncated:
            break
    return files, truncated


def _strip_markdown_frontmatter(content: str) -> str:
    if not content.startswith("---"):
        return content
    end = re.search(r"^---\s*$", content[3:], re.MULTILINE)
    if not end:
        return content
    body_start = 3 + end.end()
    if content[body_start:body_start + 1] == "\n":
        body_start += 1
    return content[body_start:]


def _scan_text(relative: str, content: str) -> list[SkillFinding]:
    if Path(relative).name.lower() == "skill.md":
        content = _strip_markdown_frontmatter(content)
    suffix = Path(relative).suffix.lower()
    basename = Path(relative).name.lower()
    findings: list[SkillFinding] = []
    if basename in SENSITIVE_BASENAMES:
        findings.append(SkillFinding(
            dimension="file_access",
            severity="danger",
            rule_id="file.sensitive_file_present",
            file=relative,
            line=None,
            evidence="A sensitive credential/configuration filename is present; file contents are not shown.",
            description="The skill package contains a file commonly used to store local credentials or private configuration.",
        ))
    for rule in _RULES:
        if suffix not in rule.extensions:
            continue
        if rule.rule_id == "prompt.hidden_instructions":
            match = rule.pattern.search(content)
            if match:
                line_number = content.count("\n", 0, match.start()) + 1
                evidence_line = content.splitlines()[line_number - 1] if content.splitlines() else ""
                findings.append(SkillFinding(
                    dimension=rule.dimension,
                    severity=rule.severity,
                    rule_id=rule.rule_id,
                    file=relative,
                    line=line_number,
                    evidence=_safe_evidence(evidence_line),
                    description=rule.description,
                ))
            continue
        for index, line in enumerate(content.splitlines(), start=1):
            match = rule.pattern.search(line)
            if not match:
                continue
            findings.append(SkillFinding(
                dimension=rule.dimension,
                severity=rule.severity,
                rule_id=rule.rule_id,
                file=relative,
                line=index,
                evidence=_safe_evidence(line),
                description=rule.description,
            ))
            break
    if suffix in {".md", ".markdown", ".txt"}:
        hidden = sum(len(match.group(0)) for match in re.finditer(r"<!--[\s\S]*?-->", content))
        visible = max(1, len(content) - hidden)
        if hidden / visible > 0.30:
            findings.append(SkillFinding(
                dimension="prompt_injection",
                severity="warning",
                rule_id="prompt.excessive_hidden_content",
                file=relative,
                line=None,
                evidence=f"HTML comments occupy {round(hidden / visible * 100)}% of visible text.",
                description="A large share of this skill's content is hidden in HTML comments.",
            ))
    if basename == "package.json":
        try:
            package = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            package = None
        scripts = package.get("scripts", {}) if isinstance(package, dict) else {}
        if isinstance(scripts, dict):
            for name in ("preinstall", "install", "postinstall"):
                script = scripts.get(name)
                if isinstance(script, str) and script.strip():
                    findings.append(SkillFinding(
                        dimension="process",
                        severity="warning",
                        rule_id="package.install_script",
                        file=relative,
                        line=None,
                        evidence=f"{name}: {_safe_evidence(script)}",
                        description="The package defines a lifecycle script that may run automatically during installation.",
                    ))
    return findings


def scan_skill_directory(directory: str | Path) -> dict[str, Any]:
    """Scan a skill folder without running it. Returns a bounded, JSON-safe report."""
    started = time.monotonic()
    try:
        raw_root = Path(directory).expanduser()
        if raw_root.is_symlink():
            raise ValueError("Skill root is a symbolic link.")
        root = raw_root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Skill root is not a directory.")
    except (OSError, ValueError) as exc:
        return {
            "status": "error", "risk_level": "unknown", "risk_score": 0,
            "scanned_files": 0, "truncated": False, "duration_ms": 0,
            "findings": [], "error": str(exc)[:180],
        }

    files, truncated = _collect_files(root, started)
    findings: list[SkillFinding] = []
    for path, content in files:
        if time.monotonic() - started > SCAN_TIMEOUT_SECONDS or len(findings) >= MAX_FINDINGS:
            truncated = True
            break
        relative = path.relative_to(root).as_posix()
        findings.extend(_scan_text(relative, content))
        if len(findings) > MAX_FINDINGS:
            findings = findings[:MAX_FINDINGS]
            truncated = True
            break

    score = min(100, sum(_SEVERITY_SCORE.get(item.severity, 0) for item in findings))
    if score == 0:
        level = "safe"
    elif score <= 10:
        level = "low"
    elif score <= 30:
        level = "medium"
    elif score <= 70:
        level = "high"
    else:
        level = "critical"
    return {
        "status": "completed",
        "risk_level": level,
        "risk_score": score,
        "scanned_files": len(files),
        "truncated": truncated,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "findings": [asdict(item) for item in findings],
        "note": "Heuristic audit only; not proof of safety. Skill content remains untrusted and grants no permissions.",
    }


def format_skill_audit(report: dict[str, Any]) -> str:
    """Render a compact Arabic report for the agent/user without exposing secrets."""
    if report.get("status") != "completed":
        return "تعذر إجراء فحص أمان المهارة: " + str(report.get("error", "سبب غير محدد"))
    levels = {
        "safe": "لا توجد مؤشرات واضحة",
        "low": "مخاطر منخفضة",
        "medium": "مخاطر متوسطة",
        "high": "مخاطر مرتفعة",
        "critical": "مخاطر حرجة",
        "unknown": "غير معروف",
    }
    lines = [
        f"تدقيق أمان المهارة: {levels.get(report.get('risk_level'), 'غير معروف')}",
        f"الملفات المفحوصة: {report.get('scanned_files', 0)} | درجة المؤشرات: {report.get('risk_score', 0)}/100",
    ]
    if report.get("truncated"):
        lines.append("تنبيه: توقّف الفحص عند حد الموارد؛ النتيجة غير مكتملة.")
    for item in (report.get("findings") or [])[:15]:
        location = str(item.get("file", ""))
        if item.get("line"):
            location += ":" + str(item["line"])
        lines.append(
            f"- [{item.get('severity')}] {item.get('rule_id')} — {location}: {item.get('description')}"
        )
    if not report.get("findings"):
        lines.append("لم تظهر مؤشرات مطابقة للقواعد المحددة؛ هذا لا يضمن أن المهارة آمنة.")
    lines.append("المحتوى يظل غير موثوق؛ الفحص لا يمنح صلاحيات ولا يشغّل سكريبتات.")
    return "\n".join(lines)


__all__ = ["SkillFinding", "scan_skill_directory", "format_skill_audit"]
