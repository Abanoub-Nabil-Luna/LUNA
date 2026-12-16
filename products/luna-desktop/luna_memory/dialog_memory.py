"""ذاكرة المحادثة: تخلّي LOKY يفتكر كل اللي اتقال في المحادثة (حتى أول رسالة) من غير ما المستخدم يعيد الشرح.

* آخر الرسائل بتتبعت كاملة (بميزانية حروف مش بعدد ثابت).
* الرسائل الأقدم اللي خرجت من النافذة بيتم استرجاع الصلة منها بالكلمات (وبالأول لو المستخدم قال «في الأول/قلتلك/بعتلك…»).
* بدون أي استدعاء لنموذج إضافي ومن غير إرسال أي حاجة خارج الطلب نفسه.
"""
from __future__ import annotations

import math
import os
import re

RECENT_CHARS = int(os.getenv('LOKY_CONTEXT_CHARS', '16000') or 16000)
MAX_RECENT = 60
FULL_TAIL = 6            # آخر كام رسالة تتبعت من غير قص (فيها محتوى الملفات)
OLD_CLIP = 1500
RECALL_CHARS = 5000
RECALL_LINE = 700

_STOP = set("""في من على الى الي عن مع هو هي هم انا انت احنا ايه ايش اي ده دي دا دى كده كدا لو لا لم لن ان ان ما ماذا
هل يا او ثم كل بعد قبل عند فيه فيها منه منها له لها لي ليا لك ليك بس طيب خلاص اللي الذي التي هذا هذه ذلك the and for are
you that this with have what was were from your can not but all any about into
تمام شكرا شكرا اوكي اوك ممكن لوكي عايز عاوز عايزه كان كانت كام ازاي ليه امتي فين مين يعني برضو كمان دلوقتي ok okay thanks""".split())

_BACKREF = re.compile(
    r"(?:في|ف)\s*(?:ال)?(?:اول|بدايه)|اول\s*(?:ال)?(?:محادثه|رساله|ما)|من\s*(?:ال)?(?:اول|بدايه|شويه)|قبل\s*كده|"
    r"فاكر|فكرني|قلتلك|قولتلك|قلتلو|بعتلك|بعتها|بعتهالك|بعتهولك|بعته|ذكرت|اللي\s*(?:فات|قلته|قولته|بعته|كتبته)|"
    r"earlier|remember|at\s+the\s+(?:start|beginning)|previous(?:ly)?|i\s+(?:told|sent|said)")
_LINK = re.compile(r"\[\[LOKY_LINK\|([^|\]]*)\|([^\]]*)\]\]")


def normalize(text: str) -> str:
    t = str(text or "").lower()
    t = re.sub(r"[ً-ٰٟـ]", "", t)
    t = t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))
    return t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def keywords(text: str) -> set[str]:
    out: set[str] = set()
    for tok in re.findall(r"\w+", normalize(text)):
        if tok in _STOP:
            continue
        for prefix in ("وال", "بال", "لل", "فال", "كال", "ال", "و", "ب", "ل"):
            if tok.startswith(prefix) and len(tok) - len(prefix) >= (4 if len(prefix) == 1 else 3):
                tok = tok[len(prefix):]
                break
        if len(tok) >= 3 and tok not in _STOP:
            out.add(tok)
    return out


def clean_text(text: str) -> str:
    """شيل ماركأب الروابط الداخلية (واحتفظ باسم الملف) عشان النموذج يفهم إيه اتعمل."""
    def sub(m):
        name = re.split(r"[\\/]", m.group(2).rstrip("/"))[-1]
        return f"{m.group(1)} ({name})" if name and name != m.group(1) else m.group(1)
    text = re.sub(r"\[\[LOKY_IMAGE\|[^\]]*\]\]", "[صورة]", str(text or ""))
    return _LINK.sub(sub, text)


def _clip(text: str, limit: int) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    return text[:head] + "\n…[اتقص للاختصار]…\n" + text[-(limit - head):]


def _content(msg: dict) -> str:
    content = msg.get("content", "")
    if isinstance(content, list):
        content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return clean_text(content)


def build_model_context(conversation: list[dict], query: str = "", recent_chars: int | None = None,
                        max_recent: int = MAX_RECENT) -> list[dict]:
    """رجّع رسائل نظيفة {'role','content'} للنموذج: النظام (+ ذكريات صلة من أول المحادثة) + آخر الرسائل."""
    budget = RECENT_CHARS if recent_chars is None else recent_chars
    system = {"role": "system", "content": str(conversation[0].get("content", ""))} if conversation else None
    body = [m for m in (conversation[1:] if system else conversation)
            if m.get("role") in ("user", "assistant") and _content(m).strip()]
    picked: list[dict] = []
    used = 0
    for pos, msg in enumerate(reversed(body)):
        limit = 12000 if pos < FULL_TAIL else OLD_CLIP
        text = _clip(_content(msg), limit)
        if picked and (used + len(text) > budget or len(picked) >= max_recent):
            break
        picked.append({"role": msg["role"], "content": text})
        used += len(text)
    picked.reverse()
    older = body[: len(body) - len(picked)]

    recall = _recall(older, query) if older else ""
    if system and recall:
        system = {"role": "system", "content": system["content"] + "\n\n" + recall}
    out = ([system] if system else []) + picked
    return out


def _recall(older: list[dict], query: str) -> str:
    q = keywords(query)
    back = bool(_BACKREF.search(normalize(query)))
    if not q and not back:
        return ""
    docs = [(_content(m), keywords(_content(m))) for m in older]
    df: dict[str, int] = {}
    for _, kws in docs:
        for k in kws:
            df[k] = df.get(k, 0) + 1
    n = len(docs)
    scored = []
    for i, (_, kws) in enumerate(docs):
        hit = q & kws
        score = sum(math.log(1 + n / df[k]) for k in hit)
        rare = any(df[k] <= 2 and len(k) >= 4 for k in hit)
        if score >= 2.0 and (len(hit) >= min(2, len(q)) or rare):
            scored.append((score, i))
    chosen: set[int] = set()
    if back:
        chosen.update(range(min(6, n)))           # أول الكلام في المحادثة
    for _, i in sorted(scored, reverse=True)[:5]:
        chosen.add(i)
        if older[i].get("role") == "user" and i + 1 < n:
            chosen.add(i + 1)                      # ورده
        elif older[i].get("role") == "assistant" and i > 0:
            chosen.add(i - 1)                      # وسؤاله
    if not chosen:
        return ""
    lines, total = [], 0
    for i in sorted(chosen):
        who = "المستخدم" if older[i]["role"] == "user" else "LUNA"
        line = f"- {who}: " + _clip(docs[i][0].strip().replace("\n", " "), RECALL_LINE * 2 if back and i < 6 else RECALL_LINE)
        if total + len(line) > RECALL_CHARS:
            break
        lines.append(line); total += len(line)
    return ("[ذاكرة المحادثة — كلام أقدم في نفس المحادثة له صلة بسؤاله دلوقتي. اعتبره معلومات أكيدة قالها المستخدم أو "
            "قلتها له، واستخدمها من غير ما تطلب منه يعيد الشرح]\n" + "\n".join(lines))
