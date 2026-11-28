"""Tests for the shared session policy and the proactive coordinator bridge."""
import tempfile
import unittest
from pathlib import Path

from luna_ayo_modules.policy import ContextPolicy
from luna_ayo_modules.proactive import ProactiveEngine, Suggestion
from luna_integrations.knowledge import KnowledgeBase
from luna_integrations.policy_bridge import SessionPolicy
from luna_integrations.proactive import SCREEN_CHECK_KEY, ProactiveCoordinator


class SessionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = SessionPolicy()

    def test_defaults_allow_memory_and_proactive(self):
        self.assertTrue(self.policy.allow("memory_write"))
        self.assertTrue(self.policy.allow("proactive"))

    def test_gaming_blocks_proactive_only(self):
        self.policy.sync_config(incognito=False, gaming=True)
        self.assertFalse(self.policy.allow("proactive"))
        self.assertTrue(self.policy.allow("memory_write"))
        self.assertIn("gaming", self.policy.why_blocked("proactive"))

    def test_incognito_blocks_memory_but_not_proactive(self):
        self.policy.sync_config(incognito=True, gaming=False)
        self.assertFalse(self.policy.allow("memory_write"))
        self.assertTrue(self.policy.allow("proactive"))

    def test_modes_are_in_memory_only(self):
        self.policy.sync_config(incognito=True, gaming=True)
        self.assertIn("incognito", self.policy.raw.modes)
        fresh = SessionPolicy()
        self.assertEqual(fresh.raw.modes, set())

    def test_unknown_capability_fails_closed(self):
        self.assertFalse(self.policy.allow("not_a_capability"))


class SharedPolicyTests(unittest.TestCase):
    def test_knowledge_base_accepts_shared_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = SessionPolicy()
            base = KnowledgeBase(Path(tmp) / "knowledge.db", policy=session.raw)
            self.addCleanup(base.close)
            mid = base.remember("معلومة مشتركة")
            self.assertIsNotNone(mid)
            session.sync_config(incognito=True, gaming=False)
            self.assertIsNone(base.remember("مش المفروض يتخزن"))
            self.assertEqual(len(base.search("معلومة مشتركة")), 1)
            session.sync_config(incognito=False, gaming=False)
            self.assertIsNotNone(base.remember("رجعنا عادي"))

    def test_shared_policy_knowledge_base_refuses_incognito_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = SessionPolicy()
            base = KnowledgeBase(Path(tmp) / "knowledge.db", policy=session.raw)
            self.addCleanup(base.close)
            with self.assertRaises(RuntimeError):
                base.set_incognito(lambda: False)


class ProactiveCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.policy = ContextPolicy()
        self.coord = ProactiveCoordinator(self.policy, clock=lambda: self.now[0])
        self.addCleanup(self.policy.set_mode, "gaming", False)

    def test_disabled_by_default(self):
        self.assertFalse(self.coord.enabled)
        self.assertIsNone(self.coord.tick())

    def test_first_tick_waits_for_interval(self):
        self.coord.configure(True, 60)
        self.assertIsNone(self.coord.tick())

    def test_tick_returns_screen_check_suggestion_with_reason(self):
        self.coord.configure(True, 60)
        self.now[0] += 61
        suggestion = self.coord.tick()
        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion.key, SCREEN_CHECK_KEY)
        self.assertEqual(suggestion.action_type, "screen_check")
        self.assertTrue(suggestion.reason.strip())

    def test_interval_below_minimum_is_clamped(self):
        self.coord.configure(True, 5)
        self.now[0] += ProactiveEngine.MIN_INTERVAL + 1
        self.assertIsNotNone(self.coord.tick())

    def test_one_pending_suggestion_at_a_time(self):
        self.coord.configure(True, 60)
        self.now[0] += 61
        first = self.coord.tick()
        self.now[0] += 61
        self.assertIsNone(self.coord.tick())
        self.coord.respond(first.key, True)
        self.assertIsNotNone(self.coord.tick())

    def test_respond_rejects_unknown_key(self):
        self.coord.configure(True, 60)
        self.now[0] += 61
        first = self.coord.tick()
        self.assertIsNone(self.coord.respond("wrong-key", True))
        self.now[0] += 61
        self.assertIsNone(self.coord.tick())
        self.coord.respond(first.key, False)
        self.assertIsNotNone(self.coord.tick())

    def test_gaming_mode_blocks_tick_through_policy(self):
        self.coord.configure(True, 60)
        self.policy.set_mode("gaming", True)
        self.now[0] += 61
        self.assertIsNone(self.coord.tick())
        self.policy.set_mode("gaming", False)
        self.assertIsNotNone(self.coord.tick())

    def test_disable_clears_pending(self):
        self.coord.configure(True, 60)
        self.now[0] += 61
        first = self.coord.tick()
        self.coord.configure(False, 60)
        self.assertFalse(self.coord.enabled)
        self.coord.configure(True, 60)
        self.now[0] += 61
        self.assertIsNotNone(self.coord.tick())
        del first


if __name__ == "__main__":
    unittest.main()
