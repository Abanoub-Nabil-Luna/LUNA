from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_study.loky_study_suite import StudySuite, StudySuiteError
from luna_study.loky_study_ingest import read_study_document
from luna_study.loky_tutor_engine import hint_leaks_answer, normalize_answer_text, safe_eval
from luna_study.study_knowledge_graph import KnowledgeGraph


def test_study_suite_imports_and_persists_source_metadata(tmp_path):
    suite = StudySuite(tmp_path)
    text = "قانون نيوتن الثاني يربط القوة بالكتلة والعجلة. القوة تساوي الكتلة مضروبة في العجلة."
    source = suite.import_source(
        "قوانين الحركة", text, subject="فيزياء", source_type="text"
    )
    assert source["id"]
    assert source["subject"] == "فيزياء"
    assert source["characters"] == len(text)
    assert "text" not in suite.list_sources()[0]
    restored = StudySuite(tmp_path).get_source(source["id"])
    assert restored["text"] == text


def test_study_suite_rejects_empty_or_too_short_sources(tmp_path):
    suite = StudySuite(tmp_path)
    with pytest.raises(StudySuiteError):
        suite.import_source("فارغ", "قصير")


def test_study_ingest_reads_plain_text_locally(tmp_path):
    source = tmp_path / "lecture.txt"
    source.write_text("هذه محاضرة تجريبية في الفيزياء عن قوانين الحركة.", encoding="utf-8")
    result = read_study_document(source)
    assert "قوانين الحركة" in result


def test_tutor_engine_normalizes_arabic_and_rejects_answer_leaking_hints():
    assert normalize_answer_text("أَنَّ القوةَ = الكتلة") == normalize_answer_text("ان القوة الكتله")
    assert safe_eval("2 * (3 + 4)") == 14
    assert hint_leaks_answer("الإجابة هي 14", "14")[0]


def test_knowledge_graph_rejects_cycles_and_returns_prerequisites():
    graph = KnowledgeGraph()
    assert graph.link("فيزياء", "الحركة", "فيزياء", "القوة", "prerequisite_of")["status"] == "linked"
    assert graph.prerequisites_of("فيزياء", "القوة")
    assert graph.link("فيزياء", "القوة", "فيزياء", "الحركة", "prerequisite_of")["status"] == "cycle_rejected"
