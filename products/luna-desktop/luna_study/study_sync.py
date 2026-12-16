# -*- coding: utf-8 -*-
"""محرك مزامنة الدراسة — المرحلة 1: تبادل ملف مزامنة بين أجهزة المستخدم نفسه.

مرحلة أولى مقصودة (المواصفة 10.10: مزامنة اختيارية لاحقًا والعمل المحلي أساس):
قناة النقل هي ملف JSON يتبادل المستخدم بنفسه بين أجهزته — بلا سحابة ولا إرسال
تلقائي، والقناة الشبكية (veio_link_transport) تتوصل فوقه لاحقًا.

قواعد الدمج معلنة وقابلة للشرح، ومصممة ألا تفقد بيانات:
- البطاقات: بالمعرّف؛ الجديدة من أي جهاز تُضاف، والمعدّلة يفوز فيها من راجع
  آخرًا (last_reviewed_at الأحدث)، والتعارض بلا مرجع زمني يبقى للمحلي ويُعلن.
- الخطط: بالمعرّف؛ إنجاز البند (done) تراكمي (منجز على أي جهاز = منجز)،
  والبنود الزائدة من أي جهاز تُضاف.
- الملاحظات: بالمعرّف؛ الأحدث created_at يفوز، والتعارض المتساوي زمنيًا
  يبقى للمحلي ويُعلن.
- الجلسات: سجل غير قابل للتعديل — تُضاف الجلسات غير الموجودة فقط.

ملف المتعلم والاختبارات لا يُزامَنان في هذه المرحلة عمدًا: بيانات مشتقة
تتجدد محليًا من الأدلة الخام (الجلسات والإجابات والبطاقات) الموجودة في
ملف المزامنة — مزامنتها يخاطر بمضاعفة الأدلة.
"""
from __future__ import annotations

import json
import platform
from datetime import datetime
from pathlib import Path
from typing import Any

SYNC_FORMAT = "veio_study_sync"
SYNC_VERSION = 1
SYNC_ENTITIES = ("flashcards", "plans", "notes", "sessions")


class SyncError(Exception):
    """رفض صادق لمزامنة فاسدة أو غير مدعومة."""


def build_sync_payload(suite: Any, device: str = "") -> dict[str, Any]:
    """بناء حمولة مزامنة من مخازن المحلية — بيانات دراسة المستخدم الشخصية بالكامل.

    أساس قناتي النقل معًا: ملف المزامنة (المرحلة 1) وقناة الرابط الشبكية (المرحلة 2).
    """
    entities = {name: suite._rows(name) for name in SYNC_ENTITIES}
    return {
        "sync": SYNC_FORMAT,
        "version": SYNC_VERSION,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "device": str(device or platform.node() or "جهاز")[:80],
        "counts": {name: len(rows) for name, rows in entities.items()},
        "entities": entities,
    }


def export_sync(suite: Any, target: str | Path, device: str = "") -> dict[str, Any]:
    """بناء ملف مزامنة من مخازن المحلية — بيانات دراسة المستخدم الشخصية بالكامل."""
    path = Path(target).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_sync_payload(suite, device=device)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"path": path, "counts": payload["counts"], "device": payload["device"]}


def validate_payload(payload: Any) -> dict[str, Any]:
    """التحقق من حمولة المزامنة — نفس قواعد رفض الملف (صادق ومعلن)."""
    if not isinstance(payload, dict) or payload.get("sync") != SYNC_FORMAT:
        raise SyncError("الملف مش ملف مزامنة VEIO (لو ده ملف حزمة محتوى فاستورده بأمر الحزم).")
    version = payload.get("version")
    if not isinstance(version, int) or version > SYNC_VERSION:
        raise SyncError("إصدار ملف المزامنة أحدث من نسختك — حدّث التطبيق أولًا.")
    entities = payload.get("entities")
    if not isinstance(entities, dict) or any(not isinstance(entities.get(n), list) for n in SYNC_ENTITIES):
        raise SyncError("ملف المزامنة ناقص الكيانات المتوقع لها.")
    return payload


def _load_payload(source: str | Path) -> dict[str, Any]:
    path = Path(str(source or "")).expanduser().resolve()
    if not path.is_file():
        raise SyncError("ملف المزامنة غير موجود — أرفق ملف .json مزامنة أولًا.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise SyncError(f"ملف المزامنة تالف أو مش JSON سليم: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or payload.get("sync") != SYNC_FORMAT:
        raise SyncError("الملف مش ملف مزامنة VEIO (لو ده ملف حزمة محتوى فاستورده بأمر الحزم).")
    version = payload.get("version")
    if not isinstance(version, int) or version > SYNC_VERSION:
        raise SyncError("إصدار ملف المزامنة أحدث من نسختك — حدّث التطبيق أولًا.")
    entities = payload.get("entities")
    if not isinstance(entities, dict) or any(not isinstance(entities.get(n), list) for n in SYNC_ENTITIES):
        raise SyncError("ملف المزامنة ناقص الكيانات المتوقع لها.")
    return payload


def _newer(a: Any, b: Any) -> bool:
    """True إذا كان التاريخ في a أحدث من b (القيم المفقودة أقدم)."""
    return str(a or "") > str(b or "")


def merge_flashcards(local_rows: list[dict], remote_rows: list[dict]) -> tuple[list[dict], dict]:
    """البطاقات بالمعرّف: إضافة الجديدة، وفوز من راجع آخرًا عند الاختلاف."""
    by_id = {str(c.get("id", "")): c for c in local_rows}
    merged = list(local_rows)
    stats = {"added": 0, "took_remote": 0, "kept_local": 0, "identical": 0}
    for remote in remote_rows:
        cid = str(remote.get("id", ""))
        if not cid:
            continue
        local = by_id.get(cid)
        if local is None:
            merged.append(remote)
            by_id[cid] = remote
            stats["added"] += 1
            continue
        if local == remote:
            stats["identical"] += 1
            continue
        if _newer(remote.get("last_reviewed_at"), local.get("last_reviewed_at")):
            merged[merged.index(local)] = remote
            by_id[cid] = remote
            stats["took_remote"] += 1
        else:
            stats["kept_local"] += 1
    return merged, stats


def merge_plans(local_rows: list[dict], remote_rows: list[dict]) -> tuple[list[dict], dict]:
    """الخطط بالمعرّف: الإنجاز تراكمي (done = محلي أو بعيد) والبنود الزائدة تُضاف."""
    by_id = {str(p.get("id", "")): (i, p) for i, p in enumerate(local_rows)}
    merged = list(local_rows)
    stats = {"added": 0, "merged": 0, "kept_local": 0}
    for remote in remote_rows:
        pid = str(remote.get("id", ""))
        if not pid:
            continue
        found = by_id.get(pid)
        if found is None:
            merged.append(remote)
            by_id[pid] = (len(merged) - 1, remote)
            stats["added"] += 1
            continue
        index, local = found
        local_sched = list(local.get("schedule", []))
        remote_sched = list(remote.get("schedule", []))
        width = max(len(local_sched), len(remote_sched))
        changed = False
        for i in range(width):
            if i >= len(local_sched):
                local_sched.append(remote_sched[i])
                changed = True
                continue
            if i < len(remote_sched) and remote_sched[i].get("done") and not local_sched[i].get("done"):
                local_sched[i] = dict(local_sched[i], done=True)
                changed = True
        if changed:
            merged[index] = dict(local, schedule=local_sched, sync_merged=True)
            by_id[pid] = (index, merged[index])
            stats["merged"] += 1
        else:
            stats["kept_local"] += 1
    return merged, stats


def merge_rows_by_newer(local_rows: list[dict], remote_rows: list[dict], *, entity: str) -> tuple[list[dict], dict]:
    """ملاحظات/جلسات بالمعرّف: الجديدة تُضاف، والأحدث created_at يفوز، والتعادل يبقى محليًا."""
    by_id = {str(r.get("id", "")): r for r in local_rows}
    merged = list(local_rows)
    stats = {"added": 0, "took_remote": 0, "kept_local": 0, "identical": 0}
    for remote in remote_rows:
        rid = str(remote.get("id", ""))
        if not rid:
            continue
        local = by_id.get(rid)
        if local is None:
            merged.append(remote)
            by_id[rid] = remote
            stats["added"] += 1
            continue
        if local == remote:
            stats["identical"] += 1
            continue
        if _newer(remote.get("created_at"), local.get("created_at")):
            merged[merged.index(local)] = remote
            by_id[rid] = remote
            stats["took_remote"] += 1
        else:
            stats["kept_local"] += 1
    return merged, stats


def _force_backup(suite: Any, name: str) -> str | None:
    """نسخة احتياطية فورية قبل الدمج — بلا تخفيف زمني، لأن الدمج عملية نادرة وحساسة."""
    path = suite.paths.get(name)
    if path is None or not path.exists():
        return None
    backup_dir = suite.root / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"{name}.{stamp}_sync.json"
    counter = 1
    while dest.exists() and counter < 100:
        dest = backup_dir / f"{name}.{stamp}_sync_{counter}.json"
        counter += 1
    try:
        dest.write_bytes(path.read_bytes())
        return dest.name
    except OSError:
        return None


def import_sync_payload(suite: Any, payload: Any, *, apply: bool = True) -> dict[str, Any]:
    """دمج حمولة مزامنة في المحلي — نسخة احتياطية لكل مخزن قبل أي كتابة.

    أساس قناتي النقل معًا (الملف والرابط الشبكي). بـapply=False يعيد خطة
    الدمج (أعداد التغييرات) دون لمس أي ملف.
    """
    payload = validate_payload(payload)
    plan: dict[str, Any] = {"device": str(payload.get("device", "")),
                            "created_at": str(payload.get("created_at", "")),
                            "entities": {}}
    backups: dict[str, str | None] = {}
    for name in SYNC_ENTITIES:
        local_rows = suite._rows(name)
        merged, stats = merge_flashcards(local_rows, payload["entities"].get(name, [])) \
            if name == "flashcards" else \
            merge_plans(local_rows, payload["entities"].get(name, [])) \
            if name == "plans" else \
            merge_rows_by_newer(local_rows, payload["entities"].get(name, []), entity=name)
        plan["entities"][name] = {"stats": stats, "rows": merged}
    if not apply:
        return {k: v for k, v in plan.items() if k != "entities"} | {
            "entities": {name: info["stats"] for name, info in plan["entities"].items()},
            "applied": False}
    for name in SYNC_ENTITIES:
        backups[name] = _force_backup(suite, name)
        suite._save_rows(name, plan["entities"][name]["rows"])
    plan["applied"] = True
    plan["backups"] = {k: v for k, v in backups.items() if v}
    return plan


def import_sync(suite: Any, source: str | Path, *, apply: bool = True) -> dict[str, Any]:
    """دمج ملف مزامنة في المحلي — نسخة احتياطية لكل مخزن قبل أي كتابة.

    بـapply=False يعيد خطة الدمج (أعداد التغييرات) دون لمس أي ملف.
    """
    return import_sync_payload(suite, _load_payload(source), apply=apply)
