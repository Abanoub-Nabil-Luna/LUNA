"""Standard-library tests for the luna_ayo_modules core package."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from luna_ayo_modules import browser, events, memory, perception, permissions, policy, proactive, tasks


class EventBusTests(unittest.TestCase):
    def test_subscribe_publish_and_history(self):
        bus = events.EventBus()
        seen = []
        unsubscribe = bus.subscribe("task.state", seen.append)
        bus.publish("task.state", state="running")
        bus.publish("other.event", x=1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].payload["state"], "running")
        self.assertEqual(len(bus.history("task.")), 1)
        unsubscribe()
        bus.publish("task.state", state="done")
        self.assertEqual(len(seen), 1)

    def test_wildcards(self):
        bus = events.EventBus()
        hits = []
        bus.subscribe("task.*", lambda ev: hits.append(("prefix", ev.name)))
        bus.subscribe("*", lambda ev: hits.append(("all", ev.name)))
        bus.publish("task.progress", done=1)
        self.assertEqual(hits, [("prefix", "task.progress"), ("all", "task.progress")])

    def test_handler_error_does_not_break_publisher(self):
        bus = events.EventBus()
        good = []
        bus.subscribe("x", lambda ev: 1 / 0)
        bus.subscribe("x", lambda ev: good.append(ev))
        ev = bus.publish("x")
        self.assertEqual(len(good), 1)
        self.assertEqual(ev.name, "x")


class PolicyTests(unittest.TestCase):
    def test_defaults_allow_low_risk_and_fail_closed(self):
        pol = policy.ContextPolicy()
        self.assertTrue(pol.allow("memory_write"))
        self.assertTrue(pol.allow("proactive"))
        self.assertFalse(pol.allow("not_a_capability"))
        self.assertFalse(pol.allow("mic"))

    def test_incognito_blocks_memory_and_capture(self):
        pol = policy.ContextPolicy()
        pol.set_mode("incognito", True)
        for cap in ("memory_write", "chat_persist", "screen_capture"):
            self.assertFalse(pol.allow(cap), cap)
        self.assertTrue(pol.allow("proactive"))
        self.assertIn("incognito", pol.why_blocked("memory_write"))

    def test_gaming_and_privacy_block_proactive_and_mic(self):
        pol = policy.ContextPolicy()
        pol.set_mode("gaming", True)
        self.assertFalse(pol.allow("proactive"))
        self.assertFalse(pol.allow("timed_screen_capture"))
        pol.set_mode("privacy", True)
        self.assertFalse(pol.allow("mic"))
        self.assertFalse(pol.allow("wake_word"))
        pol.grant_mic(True)
        self.assertFalse(pol.allow("mic"))  # privacy mode still blocks
        pol.set_mode("privacy", False)
        self.assertTrue(pol.allow("mic"))

    def test_policy_events(self):
        bus = events.EventBus()
        pol = policy.ContextPolicy(bus=bus)
        pol.set_mode("incognito", True)
        pol.set_mode("incognito", True)  # no change, no second event
        states = [e for e in bus.history() if e.name == "policy.changed"]
        self.assertEqual(len(states), 1)
        self.assertEqual(states[0].payload["modes"], ["incognito"])


class PermissionBrokerTests(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(permissions.classify("type_password"), "forbidden")
        self.assertEqual(permissions.classify("read_file"), "auto")
        self.assertEqual(permissions.classify("something_unknown"), "approval")

    def test_forbidden_never_allowed(self):
        broker = permissions.PermissionBroker(
            approver=lambda req: True)  # even an approver saying yes
        dec = broker.request(permissions.ActionRequest("type_password", "type secret"))
        self.assertFalse(dec.allowed)
        self.assertEqual(dec.approved_by, "policy")

    def test_auto_allowed_without_approver(self):
        broker = permissions.PermissionBroker()
        dec = broker.request(permissions.ActionRequest("read_file", "read a file"))
        self.assertTrue(dec.allowed)

    def test_approval_paths(self):
        broker = permissions.PermissionBroker(approver=lambda req: True)
        self.assertTrue(broker.request(permissions.ActionRequest("payment", "pay")).allowed)
        broker.set_approver(lambda req: False)
        self.assertFalse(broker.request(permissions.ActionRequest("payment", "pay")).allowed)

        def boom(req):
            raise RuntimeError("ui crashed")
        broker.set_approver(boom)
        dec = broker.request(permissions.ActionRequest("payment", "pay"))
        self.assertFalse(dec.allowed)  # exception = deny

        broker.set_approver(lambda req: None)
        dec = broker.request(permissions.ActionRequest("payment", "pay"))
        self.assertFalse(dec.allowed)
        self.assertEqual(dec.approved_by, "timeout")

    def test_no_approver_is_deny(self):
        broker = permissions.PermissionBroker()
        dec = broker.request(permissions.ActionRequest("payment", "pay"))
        self.assertFalse(dec.allowed)

    def test_audit_log_written_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "audit.jsonl")
            broker = permissions.PermissionBroker(audit_path=path)
            req = permissions.ActionRequest("delete_data", "delete", reversible=True)
            broker.request(req)
            with open(path, encoding="utf-8") as f:
                lines = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["request"]["action_type"], "delete_data")
            calls = []
            broker.register_undo(req.id, lambda: calls.append(1))
            self.assertTrue(broker.undo(req.id))
            self.assertEqual(calls, [1])
            self.assertFalse(broker.undo(req.id))


class Step:  # local helper to keep tests terse
    @staticmethod
    def make(name, run, verify=lambda result: True, **kw):
        return tasks.Step(name=name, run=run, verify=verify, **kw)


class TaskRunnerTests(unittest.TestCase):
    def test_step_requires_verify(self):
        with self.assertRaises(ValueError):
            tasks.Step(name="s", run=lambda ctx: None, verify=None)

    def test_successful_task_is_verified_done(self):
        runner = tasks.TaskRunner()
        order = []
        t = tasks.Task(goal="g", steps=[
            Step.make("first", lambda ctx: order.append("first") or "a", depends_on=[]),
            Step.make("second", lambda ctx: order.append("second") or "b"),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "done")
        self.assertTrue(result.verified)
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(result.completed, ["first", "second"])

    def test_verification_failure_rolls_back(self):
        runner = tasks.TaskRunner()
        undone = []
        t = tasks.Task(goal="g", steps=[
            Step.make("ok", lambda ctx: "res", undo=lambda r: undone.append(r)),
            Step.make("bad", lambda ctx: "x", verify=lambda r: False),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "failed")
        self.assertIn("verification failed", result.error)
        self.assertEqual(undone, ["res"])

    def test_dependency_order_and_cycle(self):
        runner = tasks.TaskRunner()
        order = []
        t = tasks.Task(goal="g", steps=[
            Step.make("a", lambda ctx: order.append("a") or 1, depends_on=["b"]),
            Step.make("b", lambda ctx: order.append("b") or 2),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "done")
        self.assertEqual(order, ["b", "a"])

        cyc = tasks.Task(goal="c", steps=[
            Step.make("x", lambda ctx: 1, depends_on=["y"]),
            Step.make("y", lambda ctx: 2, depends_on=["x"]),
        ])
        result = runner.run(cyc)
        self.assertEqual(result.state, "failed")
        self.assertIn("cycle", result.error)

    def test_unknown_dependency_fails(self):
        runner = tasks.TaskRunner()
        t = tasks.Task(goal="g", steps=[Step.make("a", lambda ctx: 1, depends_on=["ghost"])])
        self.assertEqual(runner.run(t).state, "failed")

    def test_permission_denied_fails_task_and_rolls_back(self):
        broker = permissions.PermissionBroker(approver=lambda req: False)
        runner = tasks.TaskRunner(broker=broker)
        undone = []
        t = tasks.Task(goal="g", steps=[
            Step.make("prep", lambda ctx: "p", undo=lambda r: undone.append(r)),
            Step.make("pay", lambda ctx: "x", action_type="payment"),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "failed")
        self.assertIn("permission denied", result.error)
        self.assertEqual(undone, ["p"])

    def test_needs_permission_state_when_broker_used(self):
        seen = []
        bus = events.EventBus()
        bus.subscribe("task.state", lambda ev: seen.append(ev.payload["state"]))
        broker = permissions.PermissionBroker(approver=lambda req: True)
        runner = tasks.TaskRunner(bus=bus, broker=broker)
        t = tasks.Task(goal="g", steps=[Step.make("pay", lambda ctx: "x", action_type="payment")])
        result = runner.run(t)
        self.assertEqual(result.state, "done")
        self.assertIn("needs_permission", seen)

    def test_cancel_during_middle_step_reports_cancelled(self):
        runner = tasks.TaskRunner()
        t = tasks.Task(goal="g", steps=[
            Step.make("trigger", lambda ctx: runner.cancel(t.id) or "x"),
            Step.make("never", lambda ctx: "y"),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "cancelled")
        self.assertNotIn("never", result.completed)

    def test_cancel_during_final_step_never_reports_done(self):
        runner = tasks.TaskRunner()
        t = tasks.Task(goal="g", steps=[
            Step.make("last", lambda ctx: runner.cancel(t.id) or "x"),
        ])
        result = runner.run(t)
        self.assertEqual(result.state, "cancelled")
        self.assertFalse(result.verified)

    def test_start_runs_in_thread_and_cancel_wakes_pause(self):
        runner = tasks.TaskRunner()
        gate = threading.Event()
        release = threading.Event()

        def blocking(ctx):
            gate.set()
            release.wait(5)
            return "ok"

        t = tasks.Task(goal="g", steps=[
            Step.make("a", lambda ctx: "1"),
            Step.make("blocked", blocking),
        ])
        thread = runner.start(t)
        gate.wait(5)
        runner.pause(t.id)
        runner.cancel(t.id)  # must wake the paused/blocking flow
        release.set()
        thread.join(5)
        self.assertEqual(t.state, "cancelled")


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = memory.MemoryStore()  # :memory:

    def tearDown(self):
        self.store.close()

    def test_add_and_duplicate_detection(self):
        mid = self.store.add("الاجتماع الساعة خمسة", kind="event")
        self.assertIsNotNone(mid)
        dup = self.store.add("الاجتماع الساعة خمسة", kind="event")
        self.assertEqual(dup, mid)

    def test_arabic_normalization_search(self):
        self.store.add("أهلاً بالعالم الجديد")
        hits = self.store.search("اهلا بالعالم")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["text"], "أهلاً بالعالم الجديد")
        short = self.store.search("عا")  # under 3 chars falls back to LIKE
        self.assertEqual(len(short), 1)

    def test_search_filters_and_empty_query(self):
        mid = self.store.add("ملاحظة المشروع", kind="note", project="luna")
        self.store.add("شيء آخر", kind="fact")
        self.assertEqual(len(self.store.search("المشروع", project="luna")), 1)
        self.assertEqual(len(self.store.search("المشروع", tier="core")), 0)
        self.assertEqual(self.store.search(""), [])
        self.assertEqual(self.store.get(mid)["project"], "luna")
        self.assertNotIn("norm", self.store.get(mid))

    def test_update_delete_and_promote(self):
        mid = self.store.add("نص قديم")
        self.assertTrue(self.store.update(mid, text="نص جديد", tier="core"))
        self.assertEqual(self.store.get(mid)["tier"], "core")
        self.assertEqual(len(self.store.search("نص جديد")), 1)
        self.assertEqual(len(self.store.search("نص قديم")), 0)
        self.assertTrue(self.store.delete(mid))
        self.assertIsNone(self.store.get(mid))
        self.assertFalse(self.store.delete(9999))

    def test_update_rejects_invalid_fields(self):
        mid = self.store.add("نص")
        with self.assertRaises(ValueError):
            self.store.update(mid, hack="x")
        with self.assertRaises(ValueError):
            self.store.add("", kind="fact")
        with self.assertRaises(ValueError):
            self.store.add("نص", kind="bad-kind")

    def test_delete_all_requires_confirm(self):
        self.store.add("نص")
        with self.assertRaises(PermissionError):
            self.store.delete_all()
        self.assertEqual(self.store.delete_all(confirm=True), 1)

    def test_policy_blocks_memory_write(self):
        bus = events.EventBus()
        blocked = []
        bus.subscribe("memory.blocked", lambda ev: blocked.append(ev.payload))
        pol = policy.ContextPolicy(bus=bus)
        pol.set_mode("incognito", True)
        store = memory.MemoryStore(policy=pol, bus=bus)
        try:
            self.assertIsNone(store.add("مش المفروض يتخزن"))
            self.assertEqual(len(blocked), 1)
            self.assertEqual(len(store.search("يتخزن")), 0)
        finally:
            store.close()

    def test_graph_export_import_backup(self):
        a = self.store.add("الذاكرة الأولى")
        b = self.store.add("الذاكرة الثانية")
        self.store.link(a, b, "related")
        with tempfile.TemporaryDirectory() as tmp:
            export_path = os.path.join(tmp, "mem.json")
            backup_path = os.path.join(tmp, "mem.db")
            count = self.store.export_json(export_path)
            self.assertEqual(count, 2)
            self.store.backup(backup_path)
            self.assertTrue(os.path.exists(backup_path))

            other = memory.MemoryStore()  # fresh store
            try:
                imported = other.import_json(export_path)
                self.assertEqual(imported, 2)
                graph = other.graph()
                self.assertEqual(len(graph["nodes"]), 2)
                self.assertEqual(len(graph["edges"]), 1)
            finally:
                other.close()

    def test_import_json_rejects_bad_export_without_partial_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = os.path.join(tmp, "bad.json")
            with open(bad_path, "w", encoding="utf-8") as f:
                json.dump({"nodes": [{"id": 1, "text": "سليم", "kind": "fact", "tier": "recent"}],
                           "edges": []}, f, ensure_ascii=False)
            # validate that the happy path still works before testing the bad files
            other = memory.MemoryStore()
            try:
                self.assertEqual(other.import_json(bad_path), 1)
            finally:
                other.close()

            broken_files = [
                {"edges": []},                                   # nodes missing
                {"nodes": {"id": 1}, "edges": []},               # nodes not a list
                {"nodes": [{"id": 1, "text": ""}], "edges": []},  # empty text
                {"nodes": [{"id": 1, "text": "س", "kind": "nope"}], "edges": []},  # bad kind
                {"nodes": [{"text": "س", "kind": "fact", "tier": "recent"}], "edges": []},  # no id
                {"nodes": [], "edges": [{"src": 1}]},            # edge missing dst
            ]
            for i, payload in enumerate(broken_files):
                broken_path = os.path.join(tmp, f"broken{i}.json")
                with open(broken_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False)
                store = memory.MemoryStore()
                try:
                    with self.assertRaises(ValueError):
                        store.import_json(broken_path)
                    self.assertEqual(len(store.graph()["nodes"]), 0)  # nothing was imported
                finally:
                    store.close()

    def test_short_term_context_is_memory_only(self):
        ctx = memory.ShortTermContext(max_turns=3)
        ctx.add("user", "مرحبا")
        ctx.add("assistant", "أهلا")
        self.assertEqual(len(ctx.window()), 2)
        ctx.add("user", "1")
        ctx.add("user", "2")
        ctx.add("user", "3")
        self.assertEqual(len(ctx.window()), 3)
        self.assertEqual(ctx.window()[0]["text"], "1")


class ProactiveTests(unittest.TestCase):
    def _engine(self, **kw):
        return proactive.ProactiveEngine(policy.ContextPolicy(), clock=lambda: kw.get("now", 1000.0), **{
            k: v for k, v in kw.items() if k != "now"})

    def test_disabled_by_default(self):
        engine = self._engine()
        self.assertIsNone(engine.tick())

    def test_interval_bounds_enforced(self):
        engine = self._engine()
        with self.assertRaises(ValueError):
            engine.enable(10)
        engine.enable(30)

    def test_suggestion_requires_reason(self):
        with self.assertRaises(ValueError):
            proactive.Suggestion(key="k", text="t", reason="  ")

    def test_tick_rate_limit_and_cooldown(self):
        clock = {"now": 1000.0}
        engine = proactive.ProactiveEngine(
            policy.ContextPolicy(), clock=lambda: clock["now"], cooldown_s=600.0, max_per_hour=2)
        engine.register_source(lambda: proactive.Suggestion("k1", "نص", "سبب"))
        engine.enable(30)

        self.assertIsNone(engine.tick())  # interval not elapsed
        clock["now"] += 31
        first = engine.tick()
        self.assertIsNotNone(first)
        engine.respond(first.key, False)  # resolve pending so a new one may be shown
        clock["now"] += 31
        self.assertIsNone(engine.tick())  # cooldown still active
        clock["now"] += 3600
        self.assertIsNotNone(engine.tick())

    def test_max_per_hour(self):
        clock = {"now": 1000.0}
        engine = proactive.ProactiveEngine(
            policy.ContextPolicy(), clock=lambda: clock["now"], cooldown_s=0.0, max_per_hour=1)
        engine.register_source(lambda: proactive.Suggestion(
            f"k{time.time()}", "نص", "سبب"))
        engine.enable(30)
        clock["now"] += 31
        first = engine.tick()
        self.assertIsNotNone(first)
        engine.respond(first.key, False)
        self.assertIsNone(engine.tick())  # one suggestion per hour max

    def test_respond_resolution(self):
        engine = self._engine()
        engine.register_source(lambda: proactive.Suggestion("k1", "نص", "سبب"))
        engine.enable(30)
        engine._last_check = 0.0
        s = engine.tick()
        self.assertIsNotNone(s)
        self.assertIsNone(engine.respond("wrong-key", True))
        self.assertIsNotNone(engine.respond("k1", True))
        self.assertIsNone(engine.respond("k1", True))  # pending cleared

    def test_seen_registry_is_pruned_after_cooldown(self):
        clock = {"now": 1000.0}
        engine = proactive.ProactiveEngine(
            policy.ContextPolicy(), clock=lambda: clock["now"], cooldown_s=600.0)
        engine.enable(30)
        engine._seen = {"old": 100.0, "fresh": 950.0}  # old is past the cooldown
        clock["now"] += 31
        engine.tick()
        self.assertNotIn("old", engine._seen)
        self.assertIn("fresh", engine._seen)


class PerceptionTests(unittest.TestCase):
    def _layer(self, name, text="نص", confidence=0.9, **kw):
        return perception.Layer(
            name=name, provider=lambda req: perception.Observation(text, confidence), **kw)

    def test_first_confident_layer_wins_and_trace_records(self):
        pol = policy.ContextPolicy()
        router = perception.PerceptionRouter(
            [self._layer("window_meta", confidence=0.95), self._layer("vision", confidence=0.99)],
            pol)
        result = router.perceive(perception.Request("ما هذا؟"))
        self.assertEqual(result.layer, "window_meta")
        self.assertEqual(len(result.trace), 1)

    def test_best_result_kept_when_no_threshold(self):
        pol = policy.ContextPolicy()
        router = perception.PerceptionRouter(
            [self._layer("weak", text="ضعيف", confidence=0.2),
             self._layer("better", text="أفضل", confidence=0.5)],
            pol, threshold=0.9)
        result = router.perceive(perception.Request("q"))
        self.assertEqual(result.layer, "better")
        self.assertEqual(result.observation.text, "أفضل")

    def test_capture_blocked_by_policy(self):
        pol = policy.ContextPolicy()
        pol.set_mode("incognito", True)
        called = []
        layer = perception.Layer(
            name="vision", provider=lambda req: called.append(1) or perception.Observation("x", 1.0),
            needs_capture=True)
        router = perception.PerceptionRouter([layer], pol)
        result = router.perceive(perception.Request("q"))
        self.assertEqual(called, [])
        self.assertIn("incognito", result.trace[0]["skipped"])

    def test_off_device_requires_consent(self):
        pol = policy.ContextPolicy()
        called = []
        layer = perception.Layer(
            name="vision", provider=lambda req: called.append(1) or perception.Observation("x", 1.0),
            leaves_device=True)
        router = perception.PerceptionRouter([layer], pol)
        result = router.perceive(perception.Request("q", allow_vision_upload=False))
        self.assertIsNone(result.observation)
        self.assertIn("consent", result.trace[0]["skipped"])
        router.perceive(perception.Request("q", allow_vision_upload=True))
        self.assertEqual(called, [1])

    def test_region_required(self):
        pol = policy.ContextPolicy()
        layer = perception.Layer(name="crop", provider=lambda req: None, needs_region=True)
        router = perception.PerceptionRouter([layer], pol)
        result = router.perceive(perception.Request("q"))
        self.assertIn("no region", result.trace[0]["skipped"])

    def test_provider_exception_is_traced_not_raised(self):
        pol = policy.ContextPolicy()
        layer = perception.Layer(name="boom", provider=lambda req: 1 / 0)
        router = perception.PerceptionRouter([layer, self._layer("fallback", confidence=0.9)], pol)
        result = router.perceive(perception.Request("q"))
        self.assertEqual(result.layer, "fallback")
        self.assertIn("error", result.trace[0])


class BrowserTests(unittest.TestCase):
    def _adapter(self):
        adapter = browser.FakeBrowserAdapter()
        adapter.navigate("https://example.com")
        adapter.pages["https://example.com"] = "Login page, verify you are human"
        adapter._els = [
            browser.Element(ref="e1", role="textbox", name="username"),
            browser.Element(ref="e2", role="textbox", name="password", input_type="password"),
        ]
        return adapter

    def test_fill_refuses_password_fields(self):
        adapter = self._adapter()
        adapter.fill("e1", "user1")
        self.assertEqual(adapter.typed["e1"], "user1")
        with self.assertRaises(browser.SensitiveFieldRefusal):
            adapter.fill("e2", "secret")
        self.assertNotIn("e2", adapter.typed)

    def test_fill_unknown_ref(self):
        with self.assertRaises(KeyError):
            self._adapter().fill("missing", "x")

    def test_human_required_detection(self):
        with self.assertRaises(browser.HumanRequired):
            self._adapter().check_human_required()
        clean = browser.FakeBrowserAdapter()
        clean.pages["about:blank"] = "عادي جدا"
        clean.check_human_required()  # must not raise

    def test_registry(self):
        registry = browser.BrowserRegistry()
        registry.register("fake", self._adapter())
        registry.register("down", browser.FakeBrowserAdapter(up=False))
        self.assertEqual(registry.available(), ["fake"])
        self.assertIs(registry.get("fake"), registry._adapters["fake"])
        self.assertIs(registry.get(), registry._adapters["fake"])
        with self.assertRaises(LookupError):
            registry.get("down")
        empty = browser.BrowserRegistry()
        with self.assertRaises(LookupError):
            empty.get()


if __name__ == "__main__":
    unittest.main()
