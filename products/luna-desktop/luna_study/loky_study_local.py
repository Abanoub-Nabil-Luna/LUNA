"""Offline study engine for LOKY.

Pure functions that build real study material (quiz questions, flashcards, glossary,
Cornell cues, mind-map concepts, formula sheets, guided-lesson steps) directly from
the source text when no language model is reachable (no key, no internet, rate limit).

Nothing here invents facts: every question, answer and definition is taken from, or
is a direct transformation of, a sentence that exists in the source.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from typing import Any

_SOURCE_MARK = re.compile(r"^\s*\[(?:المصدر|source)\s*:[^\]]*\]\s*$", re.I | re.M)
_DIACRITICS = re.compile(r"[ً-ٰٟـ]")
_WORD = re.compile(r"[\w؀-ۿ][\w؀-ۿ\-']*", re.UNICODE)
_DEF_SPLIT = (r"هو|هي|هم|هما|تعني|يعني|تُعرّف بأنها|تعرف بأنها|يُعرّف بأنه|يعرف بأنه|تعرف|يعرف|"
              r"يسمى|تسمى|يُسمى|تُسمى|يطلق عليه|تطلق عليها|عبارة عن|is|are|means|refers to")
_DEF_AR = re.compile(rf"^\s*(?P<t>[^،,:؛;.\n]{{2,45}}?)\s+(?:{_DEF_SPLIT})\s+(?P<d>\S.{{10,}})$", re.I | re.S)
_DEF_COLON = re.compile(r"^\s*(?P<t>[^:：،,.\n]{2,40})\s*[:：]\s*(?P<d>\S.{14,})$", re.S)

STOP = {
    # Arabic function words and very common verbs/pronouns, normalised (no hamza/taa-marbuta variants)
    "من", "في", "على", "الى", "عن", "مع", "هذا", "هذه", "ذلك", "تلك", "التي", "الذي", "الذين", "اللذان",
    "هو", "هي", "هم", "هن", "نحن", "انا", "انت", "كان", "كانت", "يكون", "تكون", "ليس", "لم", "لن", "لا",
    "ما", "ماذا", "كيف", "متي", "اين", "اي", "كل", "بعض", "غير", "بين", "حتي", "اذا", "ان", "لكن", "او",
    "ثم", "قد", "عند", "عندما", "حيث", "بينما", "اما", "ايضا", "فقط", "جدا", "يمكن", "يتم", "تم", "يجب",
    "خلال", "بعد", "قبل", "لدي", "لذلك", "هناك", "بها", "به", "له", "لها", "منه", "عنه", "فيه", "فيها",
    "عليه", "عليها", "وهو", "وهي", "كما", "اذ", "الا", "ذات", "ذو", "نفس", "هنا", "تحت", "فوق", "حول",
    "ثاني", "ثالث", "رابع", "خامس", "اول", "اولي", "اخر", "اخري", "جديد", "كبير", "صغير", "مهم", "عام",
    "the", "and", "that", "with", "from", "this", "which", "are", "was", "were", "into", "their", "for",
    "has", "have", "been", "can", "also", "not", "but", "its", "than", "then", "when", "where", "while",
}


def norm(value: str) -> str:
    text = _DIACRITICS.sub("", str(value or "").casefold())
    for old, new in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(old, new)
    return re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE).strip()


def stem(word: str) -> str:
    """Normalise and drop the Arabic definite article / simple proclitics."""
    w = norm(word).replace(" ", "")
    for prefix in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if w.startswith(prefix) and len(w) - len(prefix) >= 3:
            return w[len(prefix):]
    return w


def split_prefix(token: str) -> tuple[str, str]:
    """('و', 'الأكسجين') for 'والأكسجين'; ('ل', 'الاستخدام') for 'للاستخدام'; else ('', token)."""
    m = re.match(r"^([وبكف])(ال.{2,})$", token)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^ل(ل.{2,})$", token)
    if m and len(m.group(1)) >= 4:
        return "ل", "ا" + "ل" + m.group(1)[1:]
    return "", token


def clean_text(text: str) -> str:
    return _SOURCE_MARK.sub("", str(text or "")).strip()


def sentences(text: str, min_len: int = 25, max_len: int = 400) -> list[str]:
    out, seen = [], set()
    for raw in re.split(r"(?<=[.!؟?۔])\s+|\n+", clean_text(text)):
        s = re.sub(r"\s+", " ", raw).strip(" •-\t")
        if min_len <= len(s) <= max_len:
            key = norm(s)[:120]
            if key not in seen:
                seen.add(key)
                out.append(s)
    return out


def paragraphs(text: str) -> list[str]:
    return [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n", clean_text(text)) if len(p.strip()) >= 25]


def definitions(text: str) -> list[dict[str, str]]:
    """Terms the source itself defines ("X هو ...", "X: ...", "X is ...")."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for s in sentences(text, 20, 600):
        m = _DEF_AR.match(s) or _DEF_COLON.match(s)
        if not m:
            continue
        term = m.group("t").strip(" -•\"'«»")
        if not term or len(term.split()) > 4 or stem(term.split()[0]) in STOP or norm(term.split()[0]) in STOP:
            continue
        key = stem(term)
        if key in seen or len(key) < 3:
            continue
        seen.add(key)
        found.append({"term": term, "definition": m.group("d").strip().rstrip("."), "sentence": s})
    return found


def key_terms(text: str, limit: int = 40) -> list[dict[str, Any]]:
    """Rank likely technical terms; keep the surface form the author used."""
    body = clean_text(text)
    surfaces: dict[str, Counter] = {}
    counts: Counter = Counter()
    has_article: Counter = Counter()
    for w in _WORD.findall(body):
        if w.isdigit():
            continue
        key = stem(w)
        n = norm(w).replace(" ", "")
        if len(key) < 3 or n in STOP or key in STOP:
            continue
        counts[key] += 1
        surfaces.setdefault(key, Counter())[w] += 1
        if n.startswith(("ال", "وال", "بال")) or (w[:1].isupper() and w.isascii()):
            has_article[key] += 1
    defined = {stem(d["term"].split()[0]): d["term"] for d in definitions(body)}
    ranked = []
    for key, freq in counts.items():
        surface = split_prefix(surfaces[key].most_common(1)[0][0])[1]
        score = freq * 1.5 + (3 if has_article[key] else 0) + (1 if len(key) >= 6 else 0) + (6 if key in defined else 0)
        # Without an article a one-off token is usually a verb/adjective/inflected form, not a concept.
        if not has_article[key] and freq < 2 and key not in defined:
            continue
        # Bare tokens that are a word + attached pronoun ("مشتقاتها") are not clean terms.
        if not has_article[key] and re.search(r"(?:ها|هم|هن|كما|نا)$", key) and key not in defined:
            continue
        ranked.append({"term": defined.get(key, surface), "key": key, "count": freq, "score": score})
    ranked.sort(key=lambda x: (-x["score"], x["term"]))
    return ranked[:limit]


def _blank(sentence: str, term: str) -> str | None:
    tk = stem(term.split()[0]) if term else ""
    parts = term.split()
    # blank the exact surface of the (first matching) token sequence
    pattern = re.compile(r"(?<![\w؀-ۿ])" + r"\s+".join(re.escape(p) for p in parts) + r"(?![\w؀-ۿ])")
    if pattern.search(sentence):
        return pattern.sub("_____", sentence, count=1)
    for m in _WORD.finditer(sentence):
        if stem(m.group(0)) == tk:
            prefix, core = split_prefix(m.group(0))
            return sentence[:m.start()] + prefix + "_____" + sentence[m.end():]
    return None


def _surface_in(sentence: str, term: str) -> str | None:
    parts = term.split()
    pattern = re.compile(r"(?<![\w؀-ۿ])" + r"\s+".join(re.escape(p) for p in parts) + r"(?![\w؀-ۿ])")
    m = pattern.search(sentence)
    if m:
        return m.group(0)
    tk = stem(parts[0])
    for m in _WORD.finditer(sentence):
        if stem(m.group(0)) == tk:
            return split_prefix(m.group(0))[1]
    return None


def _terms_in(sentence: str, pool: list[dict[str, Any]]) -> list[str]:
    toks = {stem(w) for w in _WORD.findall(sentence)}
    out = []
    for t in pool:
        if t["key"] in toks and t["term"] not in out:
            out.append(t["term"])
    return out


def _mutate_false(sentence: str, term: str, pool: list[str], rng: random.Random) -> tuple[str, str] | None:
    """Return (false_sentence, what_changed) by altering a number or swapping the key term."""
    m = re.search(r"\d+(?:[.,]\d+)?", sentence)
    if m:
        try:
            val = float(m.group(0).replace(",", "."))
            new = val + rng.choice([1, 2, 5, 10]) if val >= 1 else val + 1
            new_s = str(int(new)) if float(new).is_integer() else str(new)
            return sentence[:m.start()] + new_s + sentence[m.end():], f"الرقم الصحيح في المادة هو {m.group(0)}"
        except ValueError:
            pass
    surface = _surface_in(sentence, term)
    others = [p for p in pool if stem(p.split()[0]) != stem(term.split()[0])
              and not _surface_in(sentence, p)]
    if surface and others:
        repl = rng.choice(others)
        return sentence.replace(surface, repl, 1), f"المصطلح الصحيح في المادة هو «{surface}»"
    return None


def make_quiz_questions(text: str, count: int, types: list[str], seed: str = "") -> list[dict[str, Any]]:
    """Build up to *count* source-grounded questions spread across the requested types."""
    sents = sentences(text, 30, 280)
    pool = key_terms(text, 60)
    pool_terms = [t["term"] for t in pool]
    rng = random.Random(seed or "loky")
    defs = {stem(d["term"].split()[0]): d for d in definitions(text)}
    rotation = [t for t in types if t in {"mcq", "multi_select", "true_false", "fill_blank", "short_answer"}] or ["mcq"]
    questions: list[dict[str, Any]] = []
    used_questions: set[str] = set()
    sent_use: Counter = Counter()

    def candidates() -> list[tuple[str, list[str]]]:
        rows = [(s, _terms_in(s, pool)) for s in sents]
        rows = [(s, ts) for s, ts in rows if ts]
        rows.sort(key=lambda r: (sent_use[r[0]], sents.index(r[0])))
        return rows

    def build(qtype: str, sentence: str, terms: list[str]) -> dict[str, Any] | None:
        term = terms[0]
        topic = term
        expl = "من المادة: " + sentence
        if qtype == "fill_blank":
            blanked = _blank(sentence, term)
            answer = _surface_in(sentence, term)
            if not blanked or not answer:
                return None
            return {"type": "fill_blank", "question": "أكمل الفراغ: " + blanked, "answer": answer,
                    "explanation": expl, "topic": topic}
        if qtype == "mcq":
            blanked = _blank(sentence, term)
            answer = _surface_in(sentence, term)
            if not blanked or not answer:
                return None
            ak = stem(answer.split()[0])
            distract = [p for p in pool_terms if stem(p.split()[0]) != ak and not _surface_in(sentence, p)]
            if len(distract) < 3:
                return None
            # prefer distractors of similar length so the answer isn't obvious by shape
            distract.sort(key=lambda p: (abs(len(p) - len(answer)), rng.random()))
            options = [answer] + distract[:3]
            rng.shuffle(options)
            return {"type": "mcq", "question": "اختر الكلمة المناسبة للفراغ: " + blanked, "options": options,
                    "correct_index": options.index(answer), "answer": answer, "explanation": expl, "topic": topic}
        if qtype == "multi_select":
            if len(terms) < 2:
                return None
            a, b = terms[0], terms[1]
            sa, sb = _surface_in(sentence, a), _surface_in(sentence, b)
            if not sa or not sb or sa == sb:
                return None
            blanked = _blank(_blank(sentence, a) or "", b) if _blank(sentence, a) else None
            if not blanked:
                return None
            ak, bk = stem(a.split()[0]), stem(b.split()[0])
            distract = [p for p in pool_terms if stem(p.split()[0]) not in {ak, bk} and not _surface_in(sentence, p)]
            if len(distract) < 2:
                return None
            options = [sa, sb] + distract[:2]
            order = list(range(4))
            rng.shuffle(order)
            shuffled = [options[i] for i in order]
            correct = sorted(shuffled.index(x) for x in (sa, sb))
            return {"type": "multi_select", "question": "اختر كل ما يكمل الفراغين في العبارة: " + blanked,
                    "options": shuffled, "correct_indices": correct, "answer": "، ".join([sa, sb]),
                    "explanation": expl, "topic": topic}
        if qtype == "true_false":
            make_false = len([q for q in questions if q["type"] == "true_false"]) % 2 == 1
            if make_false:
                mutated = _mutate_false(sentence, term, pool_terms, rng)
                if mutated:
                    return {"type": "true_false", "question": "صح أم خطأ: " + mutated[0], "correct_boolean": False,
                            "answer": "خطأ", "explanation": mutated[1] + ". " + expl, "topic": topic}
            return {"type": "true_false", "question": "صح أم خطأ: " + sentence, "correct_boolean": True,
                    "answer": "صح", "explanation": expl, "topic": topic}
        if qtype == "short_answer":
            d = defs.get(stem(term.split()[0]))
            if d and norm(d["sentence"]) == norm(sentence):
                return {"type": "short_answer", "question": f"ما المقصود بـ «{d['term']}»؟", "answer": d["definition"],
                        "explanation": expl, "topic": d["term"]}
            return {"type": "short_answer", "question": f"اشرح بكلماتك ما تقوله المادة عن «{term}».",
                    "answer": sentence, "explanation": expl, "topic": topic}
        return None

    attempts = 0
    while len(questions) < count and attempts < count * 12:
        qtype = rotation[len(questions) % len(rotation)]
        made = None
        for sentence, terms in candidates():
            made = build(qtype, sentence, terms)
            if made and norm(made["question"]) not in used_questions:
                sent_use[sentence] += 1
                break
            made = None
        attempts += 1
        if made is None:
            # this type cannot be built from what's left; drop it from the rotation but keep going
            if len(rotation) > 1:
                rotation = [t for t in rotation if t != qtype]
                continue
            break
        used_questions.add(norm(made["question"]))
        questions.append(made)
    return questions


def make_flashcards(text: str, count: int) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    seen: set[str] = set()
    for d in definitions(text):
        q = f"ما المقصود بـ «{d['term']}»؟"
        if norm(q) not in seen:
            seen.add(norm(q))
            cards.append({"question": q, "answer": d["definition"], "difficulty": "easy"})
    pool = key_terms(text, 60)
    for s in sentences(text, 30, 260):
        if len(cards) >= count:
            break
        terms = _terms_in(s, pool)
        if not terms:
            continue
        blanked, ans = _blank(s, terms[0]), _surface_in(s, terms[0])
        if blanked and ans and norm(blanked) not in seen:
            seen.add(norm(blanked))
            cards.append({"question": "أكمل: " + blanked, "answer": f"{ans}\n(من المادة: {s})", "difficulty": "medium"})
    return cards[:count]


def make_glossary(text: str, limit: int) -> list[dict[str, str]]:
    terms: list[dict[str, str]] = []
    used: set[str] = set()
    for d in definitions(text):
        terms.append({"term": d["term"], "definition": d["definition"]})
        used.add(stem(d["term"].split()[0]))
    sents = sentences(text, 25, 420)
    per_sentence: Counter = Counter(d["sentence"] for d in definitions(text))
    for t in key_terms(text, limit * 3):
        if len(terms) >= limit:
            break
        if t["key"] in used:
            continue
        best = next((s for s in sents if t["key"] in {stem(w) for w in _WORD.findall(s)} and per_sentence[s] < 2), "")
        if best:
            per_sentence[best] += 1
            used.add(t["key"])
            terms.append({"term": t["term"], "definition": best})
    return terms[:limit]


def cornell(text: str, limit: int = 12) -> dict[str, Any]:
    defs = definitions(text)
    def_by_sentence = {norm(d["sentence"]): d for d in defs}
    pool = key_terms(text, 40)
    cues, notes = [], []
    used_terms: set[str] = {stem(d["term"].split()[0]) for d in defs}
    for s in sentences(text, 25, 500):
        d = def_by_sentence.get(norm(s))
        if d:
            cues.append(f"ما المقصود بـ «{d['term']}»؟")
        else:
            fresh = [t for t in _terms_in(s, pool) if stem(t.split()[0]) not in used_terms]
            if fresh:
                used_terms.add(stem(fresh[0].split()[0]))
                cues.append(f"ماذا تقول المادة عن «{fresh[0]}»؟")
            else:
                cues.append("اشرح الفكرة: " + " ".join(s.split()[:7]) + "…")
        notes.append(s)
        if len(notes) >= limit:
            break
    return {"cues": cues, "notes": notes}


def mind_map(text: str, root: str, max_nodes: int) -> dict[str, Any]:
    pool = key_terms(text, max_nodes * 2)
    labels = []
    for t in pool:
        if t["term"] not in labels:
            labels.append(t["term"][:40])
        if len(labels) >= max_nodes:
            break
    nodes = [{"id": f"n{i + 1}", "label": lab} for i, lab in enumerate(labels)]
    edges = [{"from": "root", "to": n["id"], "label": "يتضمن"} for n in nodes]
    # relate concepts that share a sentence
    sents = sentences(text, 25, 400)
    keys = {n["id"]: stem(n["label"].split()[0]) for n in nodes}
    seen_pairs: set[tuple[str, str]] = set()
    for s in sents:
        toks = {stem(w) for w in _WORD.findall(s)}
        hit = [nid for nid, k in keys.items() if k in toks]
        for i in range(len(hit) - 1):
            pair = (hit[i], hit[i + 1])
            if pair not in seen_pairs and len(edges) < max_nodes * 3:
                seen_pairs.add(pair)
                edges.append({"from": pair[0], "to": pair[1], "label": "يرتبط بـ"})
    return {"root": root[:120], "nodes": nodes, "edges": edges}


_MATH = re.compile(r"[=≤≥≈∑√∫×÷^]|\\frac|\b[A-Za-zα-ωΔΣ]\s*[=/*+\-]\s*[A-Za-z0-9α-ω(]")
_COND = re.compile(r"عندما|بشرط|إذا|اذا|يطبق|يُطبق|في حالة|ما دام|when|if |provided|only if", re.I)


def formula_sheet(text: str) -> dict[str, list[str]]:
    lines = [re.sub(r"\s+", " ", x).strip() for x in clean_text(text).splitlines() if x.strip()]
    pieces = []
    for line in lines:
        pieces.extend(sentences(line, 8, 500) or [line])
    formulas, symbols, conditions = [], [], []
    for p in pieces:
        if _MATH.search(p) or re.match(r"^\s*قانون\s+\S+", p):
            formulas.append(p)
        if _COND.search(p) and (_MATH.search(p) or "قانون" in p or "معادل" in p):
            conditions.append(p)
        m = re.search(r"(?:حيث|where)\s+(.+)", p, re.I)
        if m:
            for sym, meaning in re.findall(r"\b([A-Za-zα-ωΔΣ])\s*(?:هو|هي|تمثل|يمثل|=|:|is)?\s*((?:ال)?[؀-ۿ]{3,}(?:\s[؀-ۿ]{3,})?)", m.group(1)):
                item = f"{sym} = {meaning}"
                if item not in symbols:
                    symbols.append(item)
    uniq = lambda xs: list(dict.fromkeys(xs))
    return {"formulas": uniq(formulas)[:40], "symbols": symbols[:50], "conditions": uniq(conditions)[:40]}


def guided_plan(text: str, topic: str = "", steps: int = 6) -> list[dict[str, str]]:
    """Ordered check-questions for an offline guided lesson (question + expected answer)."""
    plan: list[dict[str, str]] = []
    topic_key = stem(topic.split()[0]) if topic.strip() and topic.strip() != "المفاهيم الأساسية" else ""
    for d in definitions(text):
        plan.append({"term": d["term"], "question": f"ما المقصود بـ «{d['term']}»؟", "expected": d["definition"],
                     "sentence": d["sentence"]})
    pool = key_terms(text, 30)
    have = {stem(p["term"].split()[0]) for p in plan}
    for s in sentences(text, 30, 300):
        terms = _terms_in(s, pool)
        if terms and stem(terms[0].split()[0]) not in have:
            have.add(stem(terms[0].split()[0]))
            plan.append({"term": terms[0], "question": f"اشرح بكلماتك: ماذا تقول المادة عن «{terms[0]}»؟",
                         "expected": s, "sentence": s})
    if topic_key:
        plan.sort(key=lambda p: 0 if topic_key in {stem(w) for w in _WORD.findall(p["term"] + " " + p["sentence"])} else 1)
    return plan[:steps]


def overlap(answer: str, expected: str) -> float:
    exp = {stem(w) for w in _WORD.findall(expected) if norm(w) not in STOP and len(stem(w)) >= 3}
    got = {stem(w) for w in _WORD.findall(answer)}
    return len(exp & got) / len(exp) if exp else 0.0


def best_sentences(question: str, text: str, limit: int = 4) -> list[str]:
    q = {stem(w) for w in _WORD.findall(question) if norm(w) not in STOP and len(stem(w)) >= 3}
    scored = []
    for i, s in enumerate(sentences(text, 15, 500)):
        toks = {stem(w) for w in _WORD.findall(s)}
        score = len(q & toks)
        if score:
            scored.append((-score, i, s))
    scored.sort()
    return [s for _, _, s in scored[:limit]]
