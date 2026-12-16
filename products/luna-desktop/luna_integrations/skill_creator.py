# -*- coding: utf-8 -*-
"""VEIO-native Agent Skill authoring, evaluation-plan, validation and packaging.

Adapted from the Apache-2.0 LobsterAI skill-creator workflow. This module uses
VEIO's existing SkillRegistry and read-only skill-security scanner. It never
executes bundled scripts, calls a model API, runs evaluations, or installs a
draft without a separate explicit confirmation.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .skills import SkillRegistry, SkillRegistryError
from .skill_security import scan_skill_directory, format_skill_audit
from .permissions import PermissionManager, PermissionLevel

MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_INSTRUCTIONS = 50_000
MAX_EVALS = 40
MAX_PROMPT = 5_000
MAX_EXPECTED = 2_000
MAX_EXPECTATIONS = 20
MAX_EXPECTATION_CHARS = 500
MAX_FILES = 120
MAX_TEXT_FILE_BYTES = 128 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 3 * 1024 * 1024
MAX_ARCHIVE_BYTES = 12 * 1024 * 1024
MAX_EVAL_FILE_BYTES = 128 * 1024

_TEXT_SCAN_SUFFIXES = {
    ".md", ".markdown", ".txt", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", ".yaml",
    ".yml", ".toml", ".ini", ".cfg", ".html", ".htm", ".svg", ".xml",
}
_ALLOWED_SUFFIXES = _TEXT_SCAN_SUFFIXES | {
    ".csv", ".pdf", ".docx", ".xlsx", ".pptx",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".wav", ".mp3", ".mp4",
}
_SENSITIVE_NAMES = {".env", ".npmrc", ".netrc", ".pypirc", "credentials.json"}
_SKIP_DIRS = {".git", ".svn", ".hg", "__pycache__", "node_modules", ".venv", "venv"}
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SkillAuthoringError(ValueError):
    """A local skill draft failed a safety, schema or filesystem check."""


def _valid_name(value: Any) -> str:
    name = str(value or "").strip().lower()
    if (
        not name
        or len(name) > MAX_NAME
        or not _NAME_RE.fullmatch(name)
        or name.startswith("-")
        or name.endswith("-")
        or "--" in name
    ):
        raise SkillAuthoringError("اسم المهارة يجب أن يكون kebab-case وبحد أقصى 64 حرفًا.")
    return name


def _safe_root(path: str | Path, *, create: bool = False) -> Path:
    raw = Path(path).expanduser()
    if raw.is_symlink():
        raise SkillAuthoringError("مجلد المهارات رابط رمزي؛ تم رفض العملية.")
    if create:
        raw.mkdir(parents=True, exist_ok=True)
    try:
        root = raw.resolve(strict=True)
    except OSError:
        raise SkillAuthoringError("مجلد المهارات غير موجود أو يتعذر الوصول إليه.") from None
    if not root.is_dir():
        raise SkillAuthoringError("مسار المهارات ليس مجلدًا.")
    return root


def _draft_root(skills_root: str | Path, *, create: bool = False) -> Path:
    root = _safe_root(skills_root, create=create)
    drafts = root / ".drafts"
    if drafts.is_symlink():
        raise SkillAuthoringError("مجلد المسودات رابط رمزي؛ تم رفض العملية.")
    if create:
        drafts.mkdir(mode=0o700, exist_ok=True)
    if not drafts.exists() or not drafts.is_dir():
        raise SkillAuthoringError("مجلد مسودات المهارات غير موجود.")
    resolved = drafts.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError:
        raise SkillAuthoringError("مجلد المسودات خارج مساحة مهارات VEIO.") from None
    return resolved


def _draft_directory(skills_root: str | Path, name: str) -> Path:
    key = _valid_name(name)
    root = _draft_root(skills_root)
    target = root / key
    if target.is_symlink() or not target.is_dir():
        raise SkillAuthoringError("مسودة المهارة غير موجودة.")
    resolved = target.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError:
        raise SkillAuthoringError("مسار المسودة خارج مجلد المسودات.") from None
    return resolved


def _validate_evals(name: str, raw: Any, draft_dir: Path | None = None) -> dict:
    if raw is None:
        raw = {"skill_name": name, "evals": []}
    if not isinstance(raw, dict) or set(raw) - {"skill_name", "evals"}:
        raise SkillAuthoringError("ملف evals.json يجب أن يحتوي skill_name وevals فقط.")
    if str(raw.get("skill_name", "")).strip() != name:
        raise SkillAuthoringError("skill_name في evals.json يجب أن يطابق اسم المهارة.")
    evals = raw.get("evals")
    if not isinstance(evals, list) or len(evals) > MAX_EVALS:
        raise SkillAuthoringError(f"قائمة evals يجب أن تكون مصفوفة وبحد أقصى {MAX_EVALS} حالة.")
    normalized = []
    seen_ids: set[int] = set()
    for item in evals:
        if not isinstance(item, dict) or set(item) - {
            "id", "prompt", "expected_output", "files", "expectations"
        }:
            raise SkillAuthoringError("كل حالة تقييم يجب أن تحتوي الحقول المعتمدة فقط.")
        eval_id = item.get("id")
        if isinstance(eval_id, bool) or not isinstance(eval_id, int) or not 1 <= eval_id <= 1_000_000:
            raise SkillAuthoringError("معرّف حالة التقييم يجب أن يكون رقمًا صحيحًا موجبًا.")
        if eval_id in seen_ids:
            raise SkillAuthoringError("معرّفات حالات التقييم يجب ألا تتكرر.")
        seen_ids.add(eval_id)
        prompt = str(item.get("prompt", "") or "").strip()
        expected = str(item.get("expected_output", "") or "").strip()
        if not prompt or len(prompt) > MAX_PROMPT:
            raise SkillAuthoringError(f"نص الطلب في حالة التقييم مطلوب وبحد أقصى {MAX_PROMPT} حرف.")
        if not expected or len(expected) > MAX_EXPECTED:
            raise SkillAuthoringError(f"النتيجة المتوقعة مطلوبة وبحد أقصى {MAX_EXPECTED} حرف.")
        expectations_raw = item.get("expectations", [])
        if (
            not isinstance(expectations_raw, list)
            or len(expectations_raw) > MAX_EXPECTATIONS
        ):
            raise SkillAuthoringError(f"expectations يجب ألا تتجاوز {MAX_EXPECTATIONS} بندًا.")
        expectations = []
        for expectation in expectations_raw:
            value = str(expectation or "").strip()
            if not value or len(value) > MAX_EXPECTATION_CHARS:
                raise SkillAuthoringError("كل expectation يجب أن يكون نصًا من 1 إلى 500 حرف.")
            expectations.append(value)

        files_raw = item.get("files", [])
        if not isinstance(files_raw, list) or len(files_raw) > 20:
            raise SkillAuthoringError("files يجب أن تكون قائمة لا تتجاوز 20 ملفًا.")
        files: list[str] = []
        for raw_file in files_raw:
            relative = str(raw_file or "").replace("\\", "/").strip()
            rel = PurePosixPath(relative)
            if (
                not relative
                or rel.is_absolute()
                or any(part in {"", ".", ".."} for part in rel.parts)
                or ":" in relative
                or len(relative) > 240
            ):
                raise SkillAuthoringError("مسار ملف التقييم غير آمن أو غير نسبي.")
            if draft_dir is not None:
                candidate = draft_dir.joinpath(*rel.parts)
                if candidate.is_symlink() or not candidate.is_file():
                    raise SkillAuthoringError(f"ملف التقييم غير موجود أو رابط رمزي: {relative}")
                try:
                    candidate.resolve(strict=True).relative_to(draft_dir)
                except (OSError, ValueError):
                    raise SkillAuthoringError(f"ملف التقييم خارج مجلد المهارة: {relative}") from None
            files.append(rel.as_posix())

        normalized.append({
            "id": eval_id,
            "prompt": prompt,
            "expected_output": expected,
            "files": files,
            "expectations": expectations,
        })
    return {"skill_name": name, "evals": normalized}


def create_skill_draft(
    skills_root: str | Path,
    *,
    name: str,
    description: str,
    instructions: str,
    license_name: str = "",
    compatibility: str = "",
    evals: Any = None,
    approved: bool = False,
) -> dict[str, Any]:
    """Create an inert draft under .drafts; it is not installed or activated."""
    PermissionManager().require('skill_creator', PermissionLevel.LOCAL_CHANGE, approved=approved)
    key = _valid_name(name)
    desc = str(description or "").strip()
    body = str(instructions or "").strip()
    license_value = str(license_name or "").strip()
    compatibility_value = str(compatibility or "").strip()
    if not desc or len(desc) > MAX_DESCRIPTION or "<" in desc or ">" in desc:
        raise SkillAuthoringError("الوصف مطلوب، بحد أقصى 1024 حرفًا، ومن دون أقواس زاوية.")
    if not body or len(body) > MAX_INSTRUCTIONS:
        raise SkillAuthoringError(f"تعليمات المهارة مطلوبة وبحد أقصى {MAX_INSTRUCTIONS} حرف.")
    if len(license_value) > 256 or len(compatibility_value) > 500:
        raise SkillAuthoringError("بيانات الترخيص أو التوافق تجاوزت الحد.")
    eval_doc = _validate_evals(key, evals)

    drafts = _draft_root(skills_root, create=True)
    target = drafts / key
    if target.exists() or target.is_symlink():
        raise SkillAuthoringError("توجد مسودة بهذا الاسم بالفعل؛ حدّثها أو احذفها أولًا.")

    stage = Path(tempfile.mkdtemp(prefix=".skill-draft-", dir=str(drafts)))
    try:
        frontmatter = [
            "---",
            f"name: {key}",
            f"description: {json.dumps(desc, ensure_ascii=False)}",
        ]
        if license_value:
            frontmatter.append(f"license: {json.dumps(license_value, ensure_ascii=False)}")
        if compatibility_value:
            frontmatter.append(f"compatibility: {json.dumps(compatibility_value, ensure_ascii=False)}")
        skill_text = "\n".join(frontmatter + ["---", "", body, ""])
        (stage / "SKILL.md").write_text(skill_text, encoding="utf-8", newline="\n")
        if eval_doc["evals"]:
            eval_dir = stage / "evals"
            eval_dir.mkdir(mode=0o700)
            (eval_dir / "evals.json").write_text(
                json.dumps(eval_doc, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        os.replace(stage, target)
    except Exception as exc:
        shutil.rmtree(stage, ignore_errors=True)
        if isinstance(exc, SkillAuthoringError):
            raise
        raise SkillAuthoringError(f"تعذر إنشاء مسودة المهارة ({type(exc).__name__}).") from None

    return {
        "name": key,
        "draft_path": str(target),
        "state": "draft",
        "installed": False,
        "eval_count": len(eval_doc["evals"]),
        "instructions_are_untrusted": True,
        "note": "المسودة لا تُفعّل ولا تشغّل ملفاتها. راجعها وافحصها قبل النشر.",
    }


def update_skill_evals(
    skills_root: str | Path,
    name: str,
    evals: Any,
) -> dict[str, Any]:
    """Write a validated evals/evals.json file atomically inside an existing draft."""
    key = _valid_name(name)
    draft = _draft_directory(skills_root, key)
    doc = _validate_evals(key, evals, draft_dir=draft)
    eval_dir = draft / "evals"
    if eval_dir.is_symlink():
        raise SkillAuthoringError("مجلد evals رابط رمزي؛ تم رفض التعديل.")
    eval_dir.mkdir(mode=0o700, exist_ok=True)
    target = eval_dir / "evals.json"
    if target.is_symlink():
        raise SkillAuthoringError("ملف evals.json رابط رمزي؛ تم رفض التعديل.")
    temp_path = None
    try:
        fd, raw_temp = tempfile.mkstemp(prefix=".evals-", suffix=".tmp", dir=str(eval_dir))
        temp_path = Path(raw_temp)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, target)
    except Exception as exc:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise SkillAuthoringError(f"تعذر حفظ حالات التقييم ({type(exc).__name__}).") from None
    return {"name": key, "eval_count": len(doc["evals"]), "path": str(target)}


def _collect_draft_files(draft: Path) -> tuple[list[tuple[Path, str]], int]:
    files: list[tuple[Path, str]] = []
    total_bytes = 0
    visited = 0
    for path in sorted(draft.rglob("*"), key=lambda p: p.as_posix().casefold()):
        if path.is_symlink():
            raise SkillAuthoringError(f"المهارة تحتوي رابطًا رمزيًا: {path.relative_to(draft).as_posix()}")
        if not path.is_file():
            continue
        rel = path.relative_to(draft)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        if path.name in _SENSITIVE_NAMES or path.name.startswith("."):
            raise SkillAuthoringError(f"ملف حساس أو مخفي غير مسموح بتغليفه: {rel.as_posix()}")
        if path.suffix.lower() not in _ALLOWED_SUFFIXES:
            raise SkillAuthoringError(f"نوع ملف غير مسموح في المهارة: {rel.as_posix()}")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise SkillAuthoringError(f"ملف المهارة تجاوز 2MB: {rel.as_posix()}")
        if path.suffix.lower() in _TEXT_SCAN_SUFFIXES and size > MAX_TEXT_FILE_BYTES:
            raise SkillAuthoringError(
                f"ملف نصي/برمجي غير قابل للفحص بالكامل؛ الحد 128KB: {rel.as_posix()}"
            )
        total_bytes += size
        visited += 1
        if visited > MAX_FILES or total_bytes > MAX_TOTAL_BYTES:
            raise SkillAuthoringError("المهارة تجاوزت حدود الملفات أو الحجم الإجمالي.")
        files.append((path, rel.as_posix()))
    if not any(rel == "SKILL.md" for _, rel in files):
        raise SkillAuthoringError("ملف SKILL.md غير موجود داخل المسودة.")
    return files, total_bytes


def validate_skill_draft(skills_root: str | Path, name: str) -> dict[str, Any]:
    """Validate manifest, files, eval schema, and bounded read-only security scan."""
    key = _valid_name(name)
    draft = _draft_directory(skills_root, key)
    files, total_bytes = _collect_draft_files(draft)
    try:
        record = SkillRegistry._parse_manifest(
            draft / "SKILL.md",
            key,
            "draft",
            max_manifest_bytes=64 * 1024,
            max_body_chars=MAX_INSTRUCTIONS,
        )
    except SkillRegistryError as exc:
        raise SkillAuthoringError(f"بيان المهارة غير صالح: {exc}") from None

    eval_count = 0
    eval_path = draft / "evals" / "evals.json"
    if eval_path.exists():
        if eval_path.is_symlink() or not eval_path.is_file() or eval_path.stat().st_size > MAX_EVAL_FILE_BYTES:
            raise SkillAuthoringError("ملف evals.json غير صالح أو تجاوز 128KB.")
        try:
            raw_evals = json.loads(eval_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            raise SkillAuthoringError("ملف evals.json ليس JSON صالحًا.") from None
        doc = _validate_evals(key, raw_evals, draft_dir=draft)
        eval_count = len(doc["evals"])

    audit = scan_skill_directory(draft)
    risk = str(audit.get("risk_level", "unknown"))
    audit_complete = audit.get("status") == "completed" and not audit.get("truncated", False)
    blocked = not audit_complete or risk == "critical"
    binary_resources = [
        relative for _path, relative in files
        if Path(relative).suffix.lower() not in _TEXT_SCAN_SUFFIXES
    ]
    manual_review = (
        risk in {"high", "critical"}
        or not audit_complete
        or bool(binary_resources)
    )
    return {
        "name": record.name,
        "description": record.description,
        "draft_path": str(draft),
        "state": "draft",
        "installed": False,
        "files": len(files),
        "total_bytes": total_bytes,
        "eval_count": eval_count,
        "evaluation_ready": eval_count >= 2,
        "opaque_reference_files": binary_resources,
        "opaque_reference_count": len(binary_resources),
        "security": {
            "status": audit.get("status"),
            "risk_level": risk,
            "risk_score": audit.get("risk_score", 0),
            "scanned_files": audit.get("scanned_files", 0),
            "truncated": bool(audit.get("truncated")),
            "summary": format_skill_audit(audit),
        },
        "publishable": not blocked,
        "requires_manual_review": manual_review,
        "note": (
            "التقييمات محددة كحالات اختبار فقط؛ لم يتم تشغيلها تلقائيًا. "
            "المحتوى والسكريبتات غير موثوقة ولا تُنفذ."
        ),
    }


def publish_skill_draft(
    skills_root: str | Path,
    name: str,
    *,
    confirm: bool = False,
    confirm_high_risk: bool = False,
    skill_registry: SkillRegistry | None = None,
    approved: bool = False,
) -> dict[str, Any]:
    """Promote one audited draft into the user skill root after explicit confirmation."""
    PermissionManager().require('skill_creator', PermissionLevel.LOCAL_CHANGE, approved=approved)
    if not confirm:
        raise SkillAuthoringError("النشر يتطلب تأكيدًا صريحًا من المستخدم.")
    key = _valid_name(name)
    root = _safe_root(skills_root, create=True)
    draft = _draft_directory(root, key)
    validation = validate_skill_draft(root, key)
    if not validation["publishable"]:
        raise SkillAuthoringError("لا يمكن نشر المسودة: فشل الفحص الأمني أو كان غير مكتمل.")
    if validation["requires_manual_review"] and not confirm_high_risk:
        raise SkillAuthoringError("المسودة تتطلب مراجعة بشرية صريحة قبل النشر.")
    target = root / key
    if target.exists() or target.is_symlink():
        raise SkillAuthoringError("يوجد تثبيت أو مجلد مستخدم بهذا الاسم بالفعل.")
    # The draft is a direct child of .drafts; check the resolved source and target.
    drafts = _draft_root(root)
    try:
        draft.resolve(strict=True).relative_to(drafts)
        target.parent.resolve(strict=True).relative_to(root)
    except (OSError, ValueError):
        raise SkillAuthoringError("مسار النشر خارج مساحة مهارات المستخدم.") from None
    os.replace(draft, target)
    if skill_registry is not None:
        skill_registry.refresh()
    return {
        "name": key,
        "installed": True,
        "scope": "user",
        "path": str(target),
        "eval_count": validation["eval_count"],
        "requires_manual_review": validation["requires_manual_review"],
    }


def package_skill_draft(
    skills_root: str | Path,
    name: str,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Build a bounded .skill ZIP from a validated draft; evaluation files are excluded."""
    key = _valid_name(name)
    draft = _draft_directory(skills_root, key)
    validation = validate_skill_draft(skills_root, key)
    if not validation["publishable"]:
        raise SkillAuthoringError("لا يمكن تغليف مسودة لم تجتز الفحص الأمني الكامل.")
    output = Path(output_dir).expanduser()
    if output.is_symlink():
        raise SkillAuthoringError("مجلد الحزم رابط رمزي؛ تم رفض الكتابة.")
    output.mkdir(parents=True, exist_ok=True)
    output = output.resolve(strict=True)
    if not output.is_dir():
        raise SkillAuthoringError("مسار الحزم ليس مجلدًا.")
    target = output / f"{key}.skill"
    if target.is_symlink():
        raise SkillAuthoringError("ملف الحزمة رابط رمزي؛ تم رفض الكتابة.")
    if target.exists():
        raise SkillAuthoringError("ملف الحزمة موجود بالفعل؛ لن يتم استبداله دون حذفه يدويًا.")
    files, total_bytes = _collect_draft_files(draft)
    selected = [(path, rel) for path, rel in files if not rel.startswith("evals/")]
    archive_bytes = 0
    fd, raw_temp = tempfile.mkstemp(prefix=f".{key}-", suffix=".tmp", dir=str(output))
    temp_path = Path(raw_temp)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path, rel in selected:
                info = zipfile.ZipInfo(f"{key}/{rel}")
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o100600 & 0xFFFF) << 16
                data = path.read_bytes()
                archive.writestr(info, data)
        archive_bytes = temp_path.stat().st_size
        if archive_bytes > MAX_ARCHIVE_BYTES:
            raise SkillAuthoringError("ملف .skill الناتج تجاوز حد 12MB.")
        os.replace(temp_path, target)
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        if isinstance(exc, SkillAuthoringError):
            raise
        raise SkillAuthoringError(f"تعذر إنشاء حزمة المهارة ({type(exc).__name__}).") from None
    return {
        "name": key,
        "package_path": str(target),
        "package_bytes": archive_bytes,
        "source_bytes": total_bytes,
        "files_packaged": len(selected),
        "evals_included": False,
        "note": "تم استبعاد evals من الحزمة المنشورة؛ لا يتم تشغيل أي ملف داخل الحزمة.",
    }


__all__ = [
    "SkillAuthoringError",
    "create_skill_draft",
    "update_skill_evals",
    "validate_skill_draft",
    "publish_skill_draft",
    "package_skill_draft",
]
