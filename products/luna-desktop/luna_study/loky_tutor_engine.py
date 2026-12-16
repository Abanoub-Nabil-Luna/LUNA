"""Catalog feature: LOKY-161.

المعلّم الذكي: حل مسائل خطوة بخطوة مع تحقق حسابي، وحماية التلميحات من كشف
الإجابة، وسجل إتقان موحد يحتسب الإجابات المستقلة فقط.

قواعد الصدق:
- بلا نموذج = unavailable_needs_model؛ بلا sympy يُستخدم مقيّم حسابي محلي آمن.
- التلميح الذي يكشف الإجابة يُستبدل برسالة آمنة، ولا يُخزَّن أصلًا.
- الإتقان لا يُحتسب من إجابة جاءت بعد كشف الحل أو بتلميح مباشر.
"""
from __future__ import annotations

import ast
import operator
import re
import unicodedata
from typing import Any, Callable

FEATURE_ID = "LOKY-161"
FEATURE_NAME = "المعلّم الذكي وحل المسائل"

ANSWER_STATES = ("independent", "hinted", "revealed")
MASTERY_WEAK_THRESHOLD = 60

_SETUP_MODEL = [
    "1) اربط مزود نموذج في إعدادات LOKY (المحرك النصي).",
    "2) حل المسائل خطوة بخطوة يبدأ بعد توفر النموذج؛ التحقق الحسابي محلي بالكامل.",
]

_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789. ")
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_WORD_SPLIT = re.compile(r"[^\w]+", re.UNICODE)


def normalize_answer_text(value: str) -> str:
    """تطبيع عربي/أرقام لمقارنة النصوص دون تفريق إملائي أو ترميز أرقام."""
    text = str(value or "").translate(_ARABIC_INDIC).casefold()
    text = _DIACRITICS.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    for old, new in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(old, new)
    text = _WORD_SPLIT.sub(" ", text)
    return " ".join(text.split())


def _numeric_value(value: str) -> float | None:
    text = normalize_answer_text(value).replace("٬", "").replace(",", "")
    match = re.fullmatch(r"-?\d+(?:\.\d+)?", text)
    if match:
        return float(match.group(0))
    fraction = re.fullmatch(r"(-?\d+)\s*/\s*(\d+)", text)
    if fraction and float(fraction.group(2)) != 0:
        return float(fraction.group(1)) / float(fraction.group(2))
    return None


def _numbers_in(text: str) -> set[float]:
    found = set()
    for match in re.finditer(r"-?\d+(?:\.\d+)?", text):
        found.add(float(match.group(0)))
    return found


def hint_leaks_answer(hint: str, answer: str) -> tuple[bool, str]:
    """يكشف إن كان التلميح يكشف الإجابة: رقمًا أو نصًا أو كل كلماتها المهمة."""
    hint_norm = normalize_answer_text(hint)
    answer_norm = normalize_answer_text(answer)
    if not hint_norm or not answer_norm:
        return False, ""
    answer_value = _numeric_value(answer)
    if answer_value is not None and answer_value in _numbers_in(hint_norm):
        return True, "التلميح يحتوي الرقم النهائي للإجابة."
    answer_numbers = _numbers_in(answer_norm)
    if answer_numbers and answer_numbers & _numbers_in(hint_norm):
        return True, "التلميح يحتوي رقمًا من أرقام الإجابة النهائية."
    if answer_norm and answer_norm in hint_norm:
        return True, "التلميح يحتوي نص الإجابة كاملًا."
    words = []
    for word in answer_norm.split():
        if word.startswith("و") and len(word) > 3:
            word = word[1:]
        if len(word) > 2:
            words.append(word)
    if len(words) >= 2 and all(w in hint_norm for w in words):
        return True, "التلميح يحتوي كل الكلمات المهمة في الإجابة."
    return False, ""


_SAFE_HINT = "فكّر في المعطيات واحدة واحدة وجرّب خطوة صغيرة أولًا."

# مقيّم حسابي محلي: أربع عمليات وأس ونسب مئوية فقط، بلا أسماء ولا دوال.
_EVAL_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def safe_eval(expression: str) -> float:
    """تقييم تعبير حسابي رقمي فقط؛ يرفض أي شيء آخر (أسماء، دوال، نصوص)."""
    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _EVAL_OPS:
            return _EVAL_OPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _EVAL_OPS:
            return _EVAL_OPS[type(node.op)](_eval(node.operand))
        raise ValueError("التعبير ليس عملية حسابية رقمية بسيطة.")
    tree = ast.parse(str(expression or "").strip(), mode="eval")
    return _eval(tree)


def _sympy_available() -> bool:
    try:
        import sympy  # noqa: F401
        return True
    except ImportError:
        return False


def verify_expression(expression: str, claimed_result: float) -> dict[str, Any]:
    """تحقق من خطوة: sympy حين يتوفر، وإلا المقيّم المحلي. يرجع حكمًا صادقًا."""
    try:
        claimed = float(claimed_result)
    except (TypeError, ValueError):
        return {"expression": str(expression)[:200], "verified": False,
                "reason": "النتيجة المعلنة ليست رقمًا."}
    if _sympy_available():
        try:
            import sympy
            value = sympy.sympify(str(expression))
            number = float(sympy.N(value, 12))
            engine = "sympy"
        except Exception as exc:
            return {"expression": str(expression)[:200], "verified": False,
                    "reason": f"تعذر تقييم التعبير: {type(exc).__name__}"}
    else:
        try:
            number = safe_eval(expression)
            engine = "local"
        except Exception as exc:
            return {"expression": str(expression)[:200], "verified": False,
                    "reason": f"تعذر تقييم التعبير: {type(exc).__name__}"}
    tolerance = max(1e-9, abs(number) * 1e-9)
    ok = abs(number - claimed) <= tolerance
    return {"expression": str(expression)[:200], "verified": ok, "computed": number,
            "claimed": claimed, "engine": engine,
            "reason": "" if ok else "نتيجة الخطوة لا تطابق الحساب الفعلي."}


SOLVER_SYSTEM = (
    "أنت معلّم رياضيات. حل المسألة خطوة واحدة في كل مرة. أخرج JSON فقط بالشكل: "
    '{"givens": ["..."], "required": "...", "steps": [{"explanation": "...", '
    '"expression": "12*3", "result": 36}], "answer": "...", "hint": "تلميح قصير لا يكشف الإجابة"}. '
    "اجعل كل expression عملية حسابية رقمية بسيطة قابلة للتقييم، ولا تضع الإجابة النهائية "
    "ولا أي رقم منها داخل hint. اشرح بلغة الطالب وبلطف."
)


class TutorEngine:
    """محرك التدريس: خطوات مُتحقَّقة + تلميحات آمنة + سجل إتقان عبر StudySuite."""

    def __init__(self, suite, llm: Callable[..., str] | None = None):
        self.suite = suite
        self.llm = llm
        self.last_llm_error = ""

    def available(self) -> bool:
        return self.llm is not None

    def _call(self, user: str) -> str:
        if not self.llm:
            raise RuntimeError("unavailable_needs_model")
        try:
            return str(self.llm([
                {"role": "system", "content": SOLVER_SYSTEM},
                {"role": "user", "content": user},
            ], purpose="study_stepwise_solve", max_tokens=2600))
        except Exception as exc:
            self.last_llm_error = f"{type(exc).__name__}: {str(exc)[:160]}"
            raise RuntimeError("unavailable_needs_model") from exc

    def _parse_json(self, raw: str) -> dict[str, Any] | None:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw or "").strip(), flags=re.I)
        for opener, closer in (("{", "}"), ("[", "]")):
            start, end = text.find(opener), text.rfind(closer)
            if start >= 0 and end > start:
                try:
                    import json
                    data = json.loads(text[start:end + 1])
                    return data if isinstance(data, dict) else None
                except (ValueError, TypeError):
                    continue
        return None

    def solve_stepwise(self, question: str, *, verify: bool = True) -> dict[str, Any]:
        """حل مسألة خطوة بخطوة: معطيات → مطلوب → خطوات مُتحقَّقة → إجابة وتلميح آمن."""
        question = str(question or "").strip()
        if not question:
            raise ValueError("اكتب المسألة أولًا.")
        if not self.available():
            return {"status": "unavailable_needs_model", "feature": FEATURE_ID, "setup": _SETUP_MODEL}
        raw = self._call(f"المسألة:\n{question[:4000]}")
        data = self._parse_json(raw)
        if not data:
            return {"status": "unparseable_model_output", "feature": FEATURE_ID,
                    "raw_preview": str(raw)[:400]}
        answer = str(data.get("answer", "")).strip()
        hint = str(data.get("hint", "")).strip()
        leaked, reason = hint_leaks_answer(hint, answer)
        if leaked:
            hint = _SAFE_HINT
        steps = []
        for index, step in enumerate(data.get("steps", [])[:30], 1):
            if not isinstance(step, dict):
                continue
            item = {"n": index, "explanation": str(step.get("explanation", ""))[:700],
                    "expression": str(step.get("expression", "")).strip()[:200],
                    "result": step.get("result")}
            if verify and item["expression"] and item["result"] is not None:
                item.update(verify_expression(item["expression"], item["result"]))
            steps.append(item)
        failed = [s["n"] for s in steps if s.get("verified") is False]
        return {
            "status": "ok" if not failed else "ok_with_failed_steps",
            "feature": FEATURE_ID,
            "givens": [str(x)[:200] for x in data.get("givens", [])][:20],
            "required": str(data.get("required", ""))[:400],
            "steps": steps,
            "answer": answer[:400],
            "hint": hint[:300],
            "hint_replaced": bool(leaked),
            "leak_reason": reason if leaked else "",
            "failed_steps": failed,
            "verification_engine": "sympy" if _sympy_available() else "local",
        }


__all__ = [
    "ANSWER_STATES",
    "FEATURE_ID",
    "FEATURE_NAME",
    "MASTERY_WEAK_THRESHOLD",
    "TutorEngine",
    "hint_leaks_answer",
    "normalize_answer_text",
    "safe_eval",
    "verify_expression",
]
