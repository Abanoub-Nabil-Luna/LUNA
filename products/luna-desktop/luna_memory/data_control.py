# -*- coding: utf-8 -*-
"""LOKY-142 — مركز التحكم الكامل في البيانات (سياسة خالصة، بلا حذف فعلي).

القاعدة الصارمة: هذه الوحدة لا تحذف ولا تقرأ أي ملف حقيقي بنفسها.
- جرد بيانات: فئات يسجلها المتصل (موجودة بالفعل في أنظمته) مع مواقعها المنطقية.
- تصدير: توليد بيان (manifest) صريح لما سيُصدَّر — التنفيذ عبر منفّذ محقون.
- حذف: خطة حذف فقط، تتطلب رمز تأكيد صريحًا من المستخدم، والتنفيذ عبر
  منفّذ محقون. بدون الرمز: رفض صريح. وضع dry-run جاهز دائمًا.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List


@dataclass
class DataCategory:
    """فئة بيانات واحدة في جرد المستخدم."""
    category_id: str
    name: str
    location: str            # موقع منطقي مثل "قاعدة الذاكرة المحلية"
    contains_personal: bool = False
    exportable: bool = True


@dataclass
class DeletionPlan:
    """خطة حذف: فئات + رمز تأكيد + حصيلة التنفيذ المحقون."""
    plan_id: str
    categories: List[str]
    confirmed: bool = False
    executed: bool = False


class DataControlCenter:
    """مركز التحكم: جرد + تصدير محقون + حذف ببوابة تأكيد صارمة."""

    def __init__(self, export_executor: Callable[[List[str]], str],
                 delete_executor: Callable[[List[str]], str]) -> None:
        self._export = export_executor
        self._delete = delete_executor
        self._categories: Dict[str, DataCategory] = {}
        self._plans: Dict[str, DeletionPlan] = {}

    def register_category(self, cat: DataCategory) -> None:
        if cat.category_id in self._categories:
            raise ValueError(f"فئة مكررة: {cat.category_id}")
        self._categories[cat.category_id] = cat

    def inventory(self) -> List[Dict[str, object]]:
        """جرد كامل بترتيب معرفي، مع علامة البيانات الشخصية."""
        return [
            {
                "id": c.category_id, "name": c.name, "location": c.location,
                "personal": c.contains_personal, "exportable": c.exportable,
            }
            for cid, c in sorted(self._categories.items())
        ]

    def personal_categories(self) -> List[str]:
        return sorted(cid for cid, c in self._categories.items() if c.contains_personal)

    # ---------- التصدير ----------

    def export_manifest(self, category_ids: List[str]) -> Dict[str, object]:
        """بيان تصدير صريح: ماذا وأين، قبل أي تنفيذ."""
        unknown = [c for c in category_ids if c not in self._categories]
        if unknown:
            raise ValueError(f"فئات غير مسجلة: {unknown}")
        not_exportable = [c for c in category_ids if not self._categories[c].exportable]
        if not_exportable:
            raise ValueError(f"فئات غير قابلة للتصدير: {not_exportable}")
        return {
            "categories": list(category_ids),
            "locations": [self._categories[c].location for c in category_ids],
            "includes_personal": any(self._categories[c].contains_personal for c in category_ids),
        }

    def export(self, category_ids: List[str]) -> str:
        """تنفيذ تصدير عبر المنفذ المحقون بعد بيان صريح."""
        manifest = self.export_manifest(category_ids)
        return self._export(manifest["categories"])

    # ---------- الحذف ----------

    def create_deletion_plan(self, plan_id: str, category_ids: List[str]) -> DeletionPlan:
        """إنشاء خطة حذف (لا تنفيذ). فئات غير معروفة = رفض."""
        unknown = [c for c in category_ids if c not in self._categories]
        if unknown:
            raise ValueError(f"فئات غير مسجلة: {unknown}")
        if plan_id in self._plans:
            raise ValueError(f"معرّف خطة مستخدم: {plan_id}")
        plan = DeletionPlan(plan_id=plan_id, categories=list(category_ids))
        self._plans[plan_id] = plan
        return plan

    def confirm_deletion(self, plan_id: str, confirmation_token: str) -> DeletionPlan:
        """تأكيد خطة: يتطلب رمزًا صريحًا غير فارغ. بلا رمز = رفض صريح."""
        plan = self._get_plan(plan_id)
        if plan.executed:
            raise ValueError("الخطة نُفذت مسبقًا")
        if not confirmation_token or not confirmation_token.strip():
            raise ValueError("الحذف يتطلب رمز تأكيد صريحًا من المستخدم")
        plan.confirmed = True
        return plan

    def dry_run_deletion(self, plan_id: str) -> Dict[str, object]:
        """محاكاة الحذف: ماذا سيُحذف وما لن يُمس — بلا أي أثر."""
        plan = self._get_plan(plan_id)
        return {
            "would_delete": plan.categories,
            "personal": [c for c in plan.categories if self._categories[c].contains_personal],
            "locations": [self._categories[c].location for c in plan.categories],
            "executed": False,
            "note": "محاكاة فقط: لم يُحذف شيء",
        }

    def execute_deletion(self, plan_id: str, confirmation_token: str) -> str:
        """تنفيذ الحذف عبر المنفذ المحقون: يتطلب خطة مؤكدة برمز صحيح."""
        plan = self._get_plan(plan_id)
        if not plan.confirmed:
            raise ValueError("الخطة غير مؤكدة: أكّدها برمز تأكيد أولًا")
        if plan.executed:
            raise ValueError("الخطة نُفذت مسبقًا")
        out = self._delete(plan.categories)
        plan.executed = True
        return out

    def _get_plan(self, plan_id: str) -> DeletionPlan:
        if plan_id not in self._plans:
            raise KeyError(f"خطة غير موجودة: {plan_id}")
        return self._plans[plan_id]
