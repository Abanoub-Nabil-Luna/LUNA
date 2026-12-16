"""Regression tests for the LUNA local-first memory architecture."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_memory.service import MemoryService
from luna_memory.semantic_memory import SemanticMemory
from luna_memory.daily_memory import DailyAdaptiveMemory
from luna_memory.context_manager import ContextManager


def test_semantic_memory_requires_explicit_remember_instruction(tmp_path):
    memory = SemanticMemory(tmp_path)
    assert memory.observe("احفظ إن اسمي أحمد وبحب البرمجة") is not None
    assert memory.observe("النهارده الجو جميل جدًا") is None
    assert len(memory.search("اسمي أحمد")) == 1


def test_semantic_memory_deduplicates_and_rejects_secret_patterns(tmp_path):
    memory = SemanticMemory(tmp_path)
    first = memory.add("أنا أفضّل الشرح باللغة العربية", source="explicit_user")
    second = memory.add("أنا أفضّل الشرح باللغة العربية", source="explicit_user")
    assert first["action"] == "added"
    assert second["action"] in {"duplicate", "merged"}
    rejected = memory.add("api_key=sk-1234567890abcdefghijklmnop")
    assert rejected["action"] == "rejected"


def test_memory_service_uses_existing_kb_provider_and_respects_policy(tmp_path):
    class FakeStore:
        def search(self, query, limit=5):
            return [{"kind": "fact", "text": "معلومة من قاعدة LUNA"}]

    class FakeKnowledge:
        _store = FakeStore()

    service = MemoryService(tmp_path, knowledge_base_provider=FakeKnowledge)
    service.add_memory("احفظ إن مشروعي اسمه LUNA", kind="user")
    context = service.context_block("LUNA")
    assert "ذاكرة محلية" in context
    assert "قاعدة LUNA" in context

    blocked = MemoryService(tmp_path / "blocked", policy_allow=lambda: False)
    blocked.add_memory("احفظ إن دي معلومة خاصة")
    assert blocked.context_block("معلومة") == ""
    assert blocked.list_items() == []


def test_daily_memory_stores_only_aggregate_interaction_signals(tmp_path):
    daily = DailyAdaptiveMemory(tmp_path)
    daily.observe_message("أنا قلتلك اختصر الإجابة")
    report = daily.report(1)
    assert "رسائل الأيام المعروضة: 1" in report
    assert "الاختصار" in report or "brevity" in report
    assert "أنا قلتلك اختصر الإجابة" not in report


def test_memory_service_deletion_requires_exact_confirmation(tmp_path):
    service = MemoryService(tmp_path)
    result = service.add_memory("معلومة شخصية للاختبار", kind="user")
    memory_id = result["item"]["id"]
    service.create_deletion_plan("test-plan", ["semantic"])
    try:
        service.confirm_deletion("test-plan", "DELETE wrong")
    except ValueError:
        pass
    else:
        raise AssertionError("incorrect deletion confirmation must be rejected")
    service.confirm_deletion("test-plan", "DELETE test-plan")
    service.execute_deletion("test-plan", "DELETE test-plan")
    assert service.delete_item(memory_id) is False


def test_context_manager_shrinks_long_context_without_mutating_original():
    manager = ContextManager()
    messages = [
        {"role": "system", "content": "قواعد ثابتة"},
        {"role": "user", "content": "سياق طويل " * 500},
    ]
    original = messages[1]["content"]
    shrunk, report = manager.fit(messages, budget=700)
    assert messages[1]["content"] == original
    assert len(shrunk[-1]["content"]) < len(original)
    assert report["truncated"] >= 1


def test_secret_detector_does_not_accept_credentials_as_memory(tmp_path):
    memory = SemanticMemory(tmp_path)
    result = memory.add("احفظ كلمة المرور: hunter2")
    assert result["action"] == "rejected"
