"""Regression tests for specialist routing and bounded subagent tasks."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_agents.orchestrator import AGENTS, Orchestrator, format_council, route, numeric_conflicts
from luna_agents.safety import parse_json, sanitize_log_text
from luna_agents.subagents import LunaSubagentManager, SubagentTaskError


def _fake_llm(messages, task_type):
    system = messages[0]["content"]
    if "رئيس مجلس مراجعة" in system:
        return '{"conflicts": [], "agreement": 90}'
    if "وحّد أفضل" in system:
        return "إجابة موحدة من الفريق."
    return "إجابة متخصصة آمنة."


def test_specialist_routing_selects_relevant_agent():
    assert route("راجع كود بايثون واختبر الخطأ") [0] in {"coder", "debugger", "qa_engineer"}
    assert "coder" in AGENTS
    assert route("اكتب رسالة بريد رسمية") [0] == "writer"


def test_orchestrator_runs_specialist_and_redacts_secrets():
    orchestrator = Orchestrator(lambda messages, task_type: "النتيجة api_key=supersecretvalue")
    result = orchestrator.run("اكتب برنامج")
    assert result["agent"] == "coder"
    assert "[redacted]" in result["answer"]
    assert "supersecretvalue" not in result["answer"]


def test_council_is_bounded_and_reports_review_state():
    orchestrator = Orchestrator(_fake_llm, max_workers=99)
    assert orchestrator.max_workers == 3
    result = orchestrator.council("حلل الكود", roles=["coder", "debugger"])
    assert len(result["roles"]) == 2
    assert result["final"] == "إجابة موحدة من الفريق."
    assert result["agreement"] == 90
    assert "مجلس المراجعة" in format_council(result)


def test_numeric_conflicts_are_detected_without_model_calls():
    conflicts = numeric_conflicts({
        "coder": "النتيجة النهائية 12 عنصرًا.",
        "analyst": "النتيجة النهائية 15 عنصرًا.",
    })
    assert conflicts


def test_subagent_lifecycle_requires_explicit_run_and_persists(tmp_path):
    store = tmp_path / "tasks.json"
    manager = LunaSubagentManager(store, orchestrator=Orchestrator(_fake_llm))
    queued = manager.create("coder", "راجع دالة الجمع", "ملف تجريبي")
    assert queued["status"] == "queued"
    finished = manager.run(queued["id"])
    assert finished["status"] == "completed"
    assert finished["result"] == "إجابة متخصصة آمنة."

    reloaded = LunaSubagentManager(store, orchestrator=Orchestrator(_fake_llm))
    assert reloaded.get(queued["id"])["status"] == "completed"
    assert reloaded.get(queued["id"])["result"] == "إجابة متخصصة آمنة."


def test_subagent_cancel_only_cancels_queued_tasks(tmp_path):
    manager = LunaSubagentManager(tmp_path / "tasks.json", orchestrator=Orchestrator(_fake_llm))
    queued = manager.create("researcher", "ابحث في موضوع محدد")
    result = manager.cancel(queued["id"])
    assert result["cancelled"] is True
    assert manager.get(queued["id"])["status"] == "cancelled"


def test_subagent_rejects_unknown_roles_and_oversized_input(tmp_path):
    manager = LunaSubagentManager(tmp_path / "tasks.json", orchestrator=Orchestrator(_fake_llm))
    try:
        manager.create("unknown", "مهمة")
    except SubagentTaskError:
        pass
    else:
        raise AssertionError("unknown roles must be rejected")
    try:
        manager.create("coder", "x" * 8001)
    except SubagentTaskError:
        pass
    else:
        raise AssertionError("oversized tasks must be rejected")


def test_safe_json_parser_and_secret_redaction():
    assert parse_json('prefix {"agreement": 88} suffix') == {"agreement": 88}
    assert parse_json("not json") is None
    cleaned = sanitize_log_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz")
    assert "abcdefghijklmnopqrstuvwxyz" not in cleaned
    assert "[redacted]" in cleaned
