"""Persistent memory (SQLite + FTS5 trigram), Arabic-aware search, tiers, graph, export/backup.
Short-term context is a separate in-memory buffer and is never written to disk."""
from __future__ import annotations
import json, re, sqlite3, threading, time
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from .events import EventBus
from .policy import ContextPolicy

TIERS = ("active", "core", "recent", "archive")
KINDS = ("fact", "event", "project", "note")
_TASHKEEL = re.compile("[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")  # harakat, superscript alef, tatweel
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def normalize_ar(text: str) -> str:
    """Search-side normalization. Lossy on purpose; the original text is always stored too."""
    t = _TASHKEEL.sub("", text).translate(_LETTERS).translate(_AR_DIGITS).lower()
    return re.sub(r"\s+", " ", t).strip()


class ShortTermContext:
    """Rolling conversation window. Memory-only; cleared on demand or restart."""

    def __init__(self, max_turns: int = 20):
        self._turns: Deque[Dict[str, str]] = deque(maxlen=max_turns)

    def add(self, role: str, text: str) -> None:
        self._turns.append({"role": role, "text": text})

    def window(self) -> List[Dict[str, str]]:
        return list(self._turns)

    def clear(self) -> None:
        self._turns.clear()


_SCHEMA = """
create table if not exists memories(
  id integer primary key autoincrement,
  kind text not null check (kind in ('fact','event','project','note')),
  text text not null,
  norm text not null,
  tier text not null default 'recent' check (tier in ('active','core','recent','archive')),
  source text not null default '',
  project text not null default '',
  occurs_at text,
  created_at real not null,
  updated_at real not null
);
create index if not exists memories_tier on memories(tier);
create index if not exists memories_project on memories(project);
create virtual table if not exists memories_fts using fts5(norm, content='memories', content_rowid='id', tokenize='trigram');
create trigger if not exists memories_ai after insert on memories begin
  insert into memories_fts(rowid, norm) values (new.id, new.norm); end;
create trigger if not exists memories_ad after delete on memories begin
  insert into memories_fts(memories_fts, rowid, norm) values ('delete', old.id, old.norm); end;
create trigger if not exists memories_au after update of norm on memories begin
  insert into memories_fts(memories_fts, rowid, norm) values ('delete', old.id, old.norm);
  insert into memories_fts(rowid, norm) values (new.id, new.norm); end;
create table if not exists links(
  src integer not null references memories(id) on delete cascade,
  dst integer not null references memories(id) on delete cascade,
  rel text not null default 'related',
  primary key (src, dst, rel)
);
"""


class MemoryStore:
    def __init__(self, path: str = ":memory:", policy: Optional[ContextPolicy] = None,
                 bus: Optional[EventBus] = None):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("pragma foreign_keys = on")
        self._db.executescript(_SCHEMA)
        self._lock = threading.RLock()
        self._policy, self._bus = policy, bus

    def _emit(self, name: str, **kw: Any) -> None:
        if self._bus:
            self._bus.publish(name, **kw)

    @staticmethod
    def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        return None if r is None else {k: r[k] for k in r.keys() if k != "norm"}

    def add(self, text: str, kind: str = "fact", tier: str = "recent", source: str = "",
            project: str = "", occurs_at: Optional[str] = None) -> Optional[int]:
        """Returns the new id, the id of an identical existing memory, or None if blocked."""
        if kind not in KINDS or tier not in TIERS:
            raise ValueError("bad kind or tier")
        text = text.strip()
        if not text:
            raise ValueError("empty memory")
        if self._policy and not self._policy.allow("memory_write"):
            self._emit("memory.blocked", reason=self._policy.why_blocked("memory_write"))
            return None
        norm, now = normalize_ar(text), time.time()
        with self._lock:
            dup = self._db.execute("select id from memories where kind=? and norm=? and project=?",
                                   (kind, norm, project)).fetchone()
            if dup:  # do not store the same thing twice
                return dup["id"]
            cur = self._db.execute(
                "insert into memories(kind,text,norm,tier,source,project,occurs_at,created_at,updated_at)"
                " values (?,?,?,?,?,?,?,?,?)", (kind, text, norm, tier, source, project, occurs_at, now, now))
            self._db.commit()
            mid = cur.lastrowid
        self._emit("memory.added", id=mid, kind=kind, tier=tier)
        return mid

    def get(self, mid: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._row(self._db.execute("select * from memories where id=?", (mid,)).fetchone())

    def update(self, mid: int, **fields: Any) -> bool:
        allowed = {"text", "kind", "tier", "source", "project", "occurs_at"}
        if not fields or set(fields) - allowed:
            raise ValueError("invalid fields")
        if fields.get("tier", "active") not in TIERS or fields.get("kind", "fact") not in KINDS:
            raise ValueError("bad kind or tier")
        if "text" in fields:
            fields["norm"] = normalize_ar(fields["text"])
        sets = ", ".join(f"{k}=?" for k in fields) + ", updated_at=?"
        with self._lock:
            cur = self._db.execute(f"update memories set {sets} where id=?",
                                   (*fields.values(), time.time(), mid))
            self._db.commit()
            ok = cur.rowcount > 0
        if ok:
            self._emit("memory.updated", id=mid, fields=sorted(k for k in fields if k != "norm"))
        return ok

    def delete(self, mid: int) -> bool:
        with self._lock:
            cur = self._db.execute("delete from memories where id=?", (mid,))
            self._db.commit()
            ok = cur.rowcount > 0
        if ok:
            self._emit("memory.deleted", id=mid)
        return ok

    def delete_all(self, confirm: bool = False) -> int:
        if not confirm:
            raise PermissionError("delete_all requires confirm=True (route through PermissionBroker)")
        with self._lock:
            n = self._db.execute("select count(*) c from memories").fetchone()["c"]
            self._db.execute("delete from memories")
            self._db.execute("insert into memories_fts(memories_fts) values ('rebuild')")
            self._db.commit()
        self._emit("memory.deleted", id="*", count=n)
        return n

    def promote(self, mid: int, tier: str) -> bool:
        return self.update(mid, tier=tier)

    def search(self, query: str, limit: int = 10, tier: Optional[str] = None,
               project: Optional[str] = None) -> List[Dict[str, Any]]:
        q = normalize_ar(query)
        if not q:
            return []
        where, args = "", []
        if tier:
            where += " and m.tier=?"; args.append(tier)
        if project is not None:
            where += " and m.project=?"; args.append(project)
        with self._lock:
            if len(q) >= 3:
                # quote the phrase so FTS syntax in user input cannot break the query
                phrase = '"' + q.replace('"', '""') + '"'
                rows = self._db.execute(
                    "select m.* from memories_fts f join memories m on m.id=f.rowid "
                    f"where memories_fts match ?{where} order by rank limit ?", (phrase, *args, limit)).fetchall()
            else:
                esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                rows = self._db.execute(
                    f"select m.* from memories m where m.norm like ? escape '\\'{where} "
                    "order by m.updated_at desc limit ?", (f"%{esc}%", *args, limit)).fetchall()
        return [self._row(r) for r in rows]

    # -- knowledge graph (data only; rendering belongs to the UI track) -------
    def link(self, a: int, b: int, rel: str = "related") -> None:
        with self._lock:
            self._db.execute("insert or ignore into links(src,dst,rel) values (?,?,?)", (a, b, rel))
            self._db.commit()

    def graph(self) -> Dict[str, Any]:
        with self._lock:
            nodes = [self._row(r) for r in self._db.execute("select * from memories")]
            edges = [dict(r) for r in self._db.execute("select src,dst,rel from links")]
        return {"nodes": nodes, "edges": edges}

    # -- export / backup -------------------------------------------------------
    def export_json(self, path: str) -> int:
        data = self.graph()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return len(data["nodes"])

    def import_json(self, path: str) -> int:
        """Import a full export. The file is validated first so a bad export
        never leaves a partially-imported store behind."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("invalid memory export: top level must be an object")
        nodes, edges = data.get("nodes"), data.get("edges")
        if not isinstance(nodes, list) or not isinstance(edges, list):
            raise ValueError("invalid memory export: 'nodes' and 'edges' lists are required")
        for node in nodes:
            if not isinstance(node, dict) or "id" not in node \
                    or not isinstance(node.get("text"), str) \
                    or not node["text"].strip():
                raise ValueError("invalid memory export: every node needs non-empty 'text'")
            if node.get("kind", "fact") not in KINDS or node.get("tier", "recent") not in TIERS:
                raise ValueError("invalid memory export: node has bad kind or tier")
        for edge in edges:
            if not isinstance(edge, dict) or not isinstance(edge.get("src"), int) \
                    or not isinstance(edge.get("dst"), int):
                raise ValueError("invalid memory export: every edge needs integer 'src' and 'dst'")
        idmap, n = {}, 0
        for node in nodes:
            new = self.add(node["text"], node.get("kind", "fact"), node.get("tier", "recent"),
                           node.get("source", ""), node.get("project", ""), node.get("occurs_at"))
            if new is not None:
                idmap[node["id"]] = new
                n += 1
        for e in edges:
            if e["src"] in idmap and e["dst"] in idmap:
                self.link(idmap[e["src"]], idmap[e["dst"]], e.get("rel", "related"))
        return n

    def backup(self, dest_path: str) -> None:
        dest = sqlite3.connect(dest_path)
        with self._lock:
            self._db.backup(dest)
        dest.close()

    def close(self) -> None:
        self._db.close()
