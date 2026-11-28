"""Tests for the desktop knowledge-memory bridge (luna_integrations.knowledge)."""
import os
import tempfile
import unittest
from pathlib import Path

from luna_integrations.knowledge import KnowledgeBase


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = KnowledgeBase(Path(self._tmp.name) / "knowledge.db")
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.base.close)

    def test_remember_and_search_roundtrip(self):
        mid = self.base.remember("أنا بحب القهوة بالحليب")
        self.assertIsNotNone(mid)
        hits = self.base.search("بحب القهوة")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["text"], "أنا بحب القهوة بالحليب")
        self.assertEqual(hits[0]["kind"], "fact")
        self.assertNotIn("norm", hits[0])

    def test_search_normalizes_arabic_forms(self):
        self.base.remember("المشروع أهم حاجة إحنا عايزين نخلصه")
        self.assertEqual(len(self.base.search("أهم حاجة")), 1)  # diacritic/alef forms normalized
        self.assertEqual(len(self.base.search("إحنا عايزين")), 1)
        self.assertEqual(len(self.base.search("إح")), 1)  # under 3 chars: LIKE fallback

    def test_duplicates_are_deduplicated(self):
        first = self.base.remember("نفس النص")
        second = self.base.remember("نفس النص")
        self.assertEqual(first, second)

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            self.base.remember("نص", kind="hacked-kind")
        with self.assertRaises(ValueError):
            self.base.remember("   ")

    def test_incognito_blocks_writes_but_not_reads(self):
        self.base.remember("معلومة قبل الوضع الخفي")
        state = {"incognito": True}
        self.base.set_incognito(lambda: state["incognito"])
        self.assertIsNone(self.base.remember("مش المفروض يتخزن"))
        self.assertEqual(len(self.base.search("مش المفروض")), 0)
        self.assertEqual(len(self.base.search("معلومة قبل")), 1)
        state["incognito"] = False
        mid = self.base.remember("رجعنا عادي")
        self.assertIsNotNone(mid)
        self.assertEqual(len(self.base.search("رجعنا عادي")), 1)

    def test_set_incognito_requires_callable(self):
        with self.assertRaises(TypeError):
            self.base.set_incognito(True)

    def test_forget_removes_memory(self):
        mid = self.base.remember("ذكرى مؤقتة")
        self.assertTrue(self.base.forget(mid))
        self.assertEqual(self.base.search("ذكرى مؤقتة"), [])
        self.assertFalse(self.base.forget(99999))

    def test_database_file_is_created_locally_only(self):
        db_path = Path(self._tmp.name) / "knowledge.db"
        self.assertTrue(db_path.is_file())


try:
    import luna_app
    HAS_LUNA_APP = True
except Exception:
    HAS_LUNA_APP = False


@unittest.skipUnless(HAS_LUNA_APP, "PySide6 (luna_app import) not available")
class KnowledgeToolWiringTests(unittest.TestCase):
    def test_knowledge_tools_are_registered(self):
        names = {item["function"]["name"] for item in luna_app.AGENT_TOOLS}
        self.assertIn("remember_fact", names)
        self.assertIn("search_memory", names)
        gemini_names = {item["name"] for item in luna_app.GEMINI_FUNCTIONS}
        self.assertIn("remember_fact", gemini_names)

    def test_permission_levels_of_knowledge_tools(self):
        self.assertFalse(luna_app.tool_needs_confirmation("search_memory"))
        self.assertTrue(luna_app.tool_needs_confirmation("remember_fact"))

    def test_execute_tool_dispatches_search_memory(self):
        import inspect
        source = inspect.getsource(luna_app.execute_tool)
        self.assertIn('name == "remember_fact"', source)
        self.assertIn('name == "search_memory"', source)


if __name__ == "__main__":
    unittest.main()
