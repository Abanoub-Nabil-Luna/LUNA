# -*- coding: utf-8 -*-
"""خريطة المعرفة — مفاهيم ومتطلبات سابقة وعلاقات، محفوظة محليًا.

مرجع الفكرة: OpenTutor knowledge_graph / Kolibri / LearningOS — تنفيذ مستقل
بلا اعتماديات فوق تخزين VEIO المحلي (study_data/knowledge_graph.json).

العلاقات المدعومة: prerequisite_of / related_to / contrasts_with / applied_in.

الصدق:
- العُقد تُنشأ من بيانات حقيقية (موضوعات ملف المتعلم والمقررات) أو بأمر المستخدم —
  لا مفاهيم وهمية.
- كشف الدورات (A قبل B قبل A) ممنوع: إضافة حافة تصنع دورة تُرفض.
- ترتيب الدراسة المقترح يعتمد على الاتجاه الصريح للحافات فقط.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

RELATIONS = ("prerequisite_of", "related_to", "contrasts_with", "applied_in")


def node_id(subject: str, topic: str) -> str:
    return f"{str(subject or 'عام').strip()}::{str(topic or '').strip()}"


class KnowledgeGraph:
    """خريطة معرفة قابلة للحفظ والاستعلام — بلا Qt وبلا شبكة."""

    def __init__(self, rows: list[dict[str, Any]] | None = None):
        data = rows or []
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: list[dict[str, Any]] = []
        for row in data:
            nid = str(row.get("id", ""))
            if nid:
                self.nodes[nid] = {"id": nid, "subject": row.get("subject", ""),
                                   "topic": row.get("topic", "")}
            for edge in row.get("edges", []):
                relation = str(edge.get("relation", ""))
                target = str(edge.get("target", ""))
                if relation in RELATIONS and target in (nid, "") or not target:
                    continue
                self.edges.append({"source": nid, "target": target, "relation": relation})

    def ensure_node(self, subject: str, topic: str) -> str:
        nid = node_id(subject, topic)
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "subject": str(subject or "عام").strip(),
                               "topic": str(topic or "").strip()}
        return nid

    def has_cycle(self, source: str, target: str, relation: str) -> bool:
        """هل إضافة source→target تصنع دورة في حافات prerequisite_of؟"""
        if relation != "prerequisite_of":
            return False
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            if edge["relation"] == "prerequisite_of":
                adjacency[edge["source"]].append(edge["target"])
        seen = set()
        queue = deque([target])
        while queue:
            current = queue.popleft()
            if current == source:
                return True
            if current in seen:
                continue
            seen.add(current)
            queue.extend(adjacency[current])
        return False

    def link(self, source_subject: str, source_topic: str,
             target_subject: str, target_topic: str, relation: str) -> dict[str, Any]:
        """يربط مفهومين — prerequisite_of يعني: الإتقان في المصدر يسبق الهدف."""
        if relation not in RELATIONS:
            raise ValueError(f"علاقة غير معروفة: {relation}. المسموح: {', '.join(RELATIONS)}")
        source = self.ensure_node(source_subject, source_topic)
        target = self.ensure_node(target_subject, target_topic)
        if any(e for e in self.edges if e["source"] == source
               and e["target"] == target and e["relation"] == relation):
            return {"status": "exists", "source": source, "target": target}
        if self.has_cycle(source, target, relation):
            return {"status": "cycle_rejected", "source": source, "target": target}
        self.edges.append({"source": source, "target": target, "relation": relation})
        return {"status": "linked", "source": source, "target": target}

    def prerequisites_of(self, subject: str, topic: str) -> list[dict[str, Any]]:
        """ما الذي يجب إتقانه قبل هذا الموضوع (حافات prerequisite_of الداخلة)."""
        nid = node_id(subject, topic)
        out = []
        for edge in self.edges:
            if edge["relation"] == "prerequisite_of" and edge["target"] == nid:
                node = self.nodes.get(edge["source"], {})
                out.append({"id": edge["source"],
                            "subject": node.get("subject", edge["source"].split("::")[0]),
                            "topic": node.get("topic", edge["source"].split("::")[-1])})
        return out

    def study_order(self, weak: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """يرتب الموضوعات الضعيفة بحيث يسبق كل متطلب سابق ضعيف ما بعده.

        weak: قائمة {subject, topic, mastery} من ملف المتعلم. العنصر الذي يعتمد
        على ضعيف آخر يُدفَع بعده — فلا يُطلب من الطالب موضوعًا وقواعده مفقودة.
        """
        weak_ids = [node_id(w.get("subject", ""), w.get("topic", "")) for w in weak]
        weak_set = set(weak_ids)
        prereq: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            if edge["relation"] == "prerequisite_of" and edge["source"] in weak_set \
                    and edge["target"] in weak_set:
                prereq[edge["target"]].append(edge["source"])
        in_degree = {nid: 0 for nid in weak_ids}
        for nid, sources in prereq.items():
            in_degree[nid] = len(set(sources) & weak_set)
        queue = deque([nid for nid in weak_ids if in_degree[nid] == 0])
        ordered = []
        while queue:
            nid = queue.popleft()
            ordered.append(nid)
            for target, sources in prereq.items():
                if nid in sources:
                    in_degree[target] -= 1
                    if in_degree[target] == 0:
                        queue.append(target)
        by_id = {node_id(w.get("subject", ""), w.get("topic", "")): w for w in weak}
        ordered.extend([nid for nid in weak_ids if nid not in ordered])
        return [by_id[nid] for nid in ordered if nid in by_id]

    def to_rows(self) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in self.edges:
            grouped[edge["source"]].append({"target": edge["target"], "relation": edge["relation"]})
        rows = []
        for nid, node in self.nodes.items():
            rows.append({"id": nid, "subject": node["subject"], "topic": node["topic"],
                         "edges": grouped.get(nid, [])})
        return rows

    @staticmethod
    def sanitize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """تنظيف الحافات اليتيمة (هدف غير موجود) عند التحميل."""
        ids = {str(r.get("id", "")) for r in rows}
        out = []
        for row in rows:
            row = dict(row)
            row["edges"] = [e for e in row.get("edges", []) if str(e.get("target", "")) in ids]
            out.append(row)
        return out


__all__ = ["RELATIONS", "KnowledgeGraph", "node_id"]
