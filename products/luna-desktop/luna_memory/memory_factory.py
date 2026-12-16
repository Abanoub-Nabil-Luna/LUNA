# -*- coding: utf-8 -*-
"""مصنع الذاكرة الموحد: الافتراضي أو mem0 أو Graphiti — بنفس عقد SemanticMemory.

الاختيار صريح بالكامل عبر LOKY_MEMORY_BACKEND:
- (فارغ/غير مضبوط) أو default أو local → SemanticMemory المحلية (سلوك التطبيق الحالي، صفر كسر).
- vector → فهرس متجهي محلي صريح (FastEmbed + sqlite-vec + نموذج ONNX محلي).
- mem0 → محرك mem0 المحلي الصارم (mem0ai — Apache-2.0) مغلفًا بالعقد الكامل.
- graphiti → محرك Graphiti (graphiti-core — Apache-2.0) مغلفًا بالعقد الكامل.
- قيمة غير معروفة → ValueError فورًا (fail-closed).
- اختيار صريح لحزمة غير مثبتة → MemoryBackendError برسالة واضحة (يُسجَّل في audit ولا صمت).

قاعدة التكامل: مصنع واحد فقط، لا نسخة ثانية من الذاكرة، والعقد واحد.
لو المحرك المبني يطبّق العقد الكامل بنفسه يُمرَّر كما هو؛ وإلا يُغلَّف في
SemanticAdapter الذي يقدّم العقد كاملًا بأمانة: ما يقدمه المحرك فعليًا يُمرَّر،
وما لا يقدمه يُعلَن بلا ادعاء (no-op صادق)، والأسرار مرفوضة قبل أي تخزين.
"""
from __future__ import annotations

import os
import re


class MemoryBackendError(RuntimeError):
    """اختيار صريح لذاكرة غير جاهزة (الحزمة غير مثبتة أو الإعداد ناقص)."""


_SECRET_RE = re.compile(
    r'(password|passwd|api[_ -]?key|secret|token|sk-[A-Za-z0-9]{8,}|gsk_[A-Za-z0-9]{8,}'
    r'|كلمة\s*(?:المرور|السر)|مفتاح\s*api|رقم\s*(?:البطاقة|الحساب))', re.I)


def selected_backend() -> str:
    """القيمة المختارة كما هي (بعد التطبيع)؛ '' تعني الافتراضي."""
    return str(os.environ.get('LOKY_MEMORY_BACKEND', '')).strip().lower()


def _reject_secrets(texts: list[str]) -> None:
    """الأسرار مرفوضة قبل أي تخزين — نفس سياسة SemanticMemory."""
    for t in texts or []:
        if _SECRET_RE.search(str(t or '')):
            raise MemoryBackendError('رفض تخزين نص يحتوي سرًا محتملًا (كلمة مرور/مفتاح/توكن).')


class SemanticAdapter:
    """يغلّف محركًا بواجهة (add/search/close) ليقدّم عقد SemanticMemory الكامل.

    الأمانة أولاً: ما يقدّمه المحرك يُمرَّر فعليًا؛ وما لا يقدّمه (دمج/نسيان/إحصاء)
    يُعلَن بقيم محايدة صريحة بلا ادعاء بقدرة غير موجودة. الأسرار مرفوضة قبل أي
    تخزين على مستوى الغلاف أيًا كان المحرك.
    """

    def __init__(self, engine, *, label: str):
        self._engine = engine
        self._label = str(label or 'engine')

    # ---- كتابة
    def add(self, texts: list[str], metas: list[dict] | None = None) -> int:
        texts = [str(t or '').strip() for t in (texts or [])]
        texts = [t for t in texts if t]
        _reject_secrets(texts)
        if not texts:
            return 0
        return int(self._engine.add(texts, metas) or 0)

    def observe(self, text: str, source: str = '', kind: str = 'semantic', **kw) -> int:
        text = str(text or '').strip()
        _reject_secrets([text])
        if not text:
            return 0
        meta = {'kind': str(kind or 'semantic'), 'source': str(source or '')}
        try:
            return int(self._engine.add([text], [meta]) or 0)
        except TypeError:
            return int(self._engine.add([text]) or 0)

    def learn_from_correction(self, wrong: str, right: str, **kw) -> int:
        wrong = str(wrong or '').strip()
        right = str(right or '').strip()
        _reject_secrets([wrong, right])
        if not right:
            return 0
        meta = {'kind': 'procedural', 'correction_of': wrong[:120]}
        try:
            return int(self._engine.add([right], [meta]) or 0)
        except TypeError:
            return int(self._engine.add([right]) or 0)

    # ---- قراءة
    def search(self, query: str, k: int = 5, user_id: str = '') -> list[dict]:
        query = str(query or '').strip()
        if not query:
            return []
        try:
            hits = self._engine.search(query, k=max(1, int(k)), user_id=user_id)
        except TypeError:
            hits = self._engine.search(query, k=max(1, int(k)))
        out = [h for h in (hits or []) if isinstance(h, dict)][:max(1, int(k))]
        for hit in out:
            # صدق العقد: المحرك الخارجي ما يقدّمش درجة ثقة → None معلنة، بلا اختراع رقم.
            hit.setdefault('confidence', None)
        return out

    def context_block(self, query: str, limit: int = 5) -> str:
        hits = self.search(query, k=max(1, int(limit)))
        lines = []
        for h in hits:
            kind = str((h.get('meta') or {}).get('kind') or 'معلومة')
            text = str(h.get('text') or '').strip()
            if text:
                lines.append(f"- ({kind}) {text}")
        if not lines:
            return ''
        return '[' + '\n'.join(lines) + ']'

    # ---- صيانة/تشخيص — بلا ادعاء بما لا يقدّمه المحرك
    def consolidate(self) -> dict[str, int]:
        return {'merged': 0, 'total': -1}

    def forget(self, keyword: str) -> int:
        return 0

    def stats(self) -> dict[str, int]:
        return {'total': -1, 'engine_note': -1}

    def close(self) -> None:
        try:
            self._engine.close()
        except Exception:
            pass


def _ensure_contract(engine, label: str):
    """محرك يطبّق العقد الكامل بنفسه؟ يمرّ كما هو. غير ذلك؟ يُغلَّف بأمانة."""
    needed = ('add', 'search', 'close', 'observe', 'context_block', 'stats')
    if all(hasattr(engine, name) for name in needed):
        return engine
    return SemanticAdapter(engine, label=label)


def build_memory_backend(root, *, _mem0_ctor=None, _graphiti_ctor=None):
    """يبني الذاكرة النشطة بعقد SemanticMemory الكامل.

    يرفع MemoryBackendError عند اختيار صريح غير جاهز — والنادي في main.py يسجّله
    في audit ويرجع للافتراضي. معاملات _mem0_ctor/_graphiti_ctor خطافات حقن للاختبار
    فقط (بلا حزم خارجية).
    """
    choice = selected_backend()
    if choice in ('', 'default', 'local'):
        from .semantic_memory import SemanticMemory
        return SemanticMemory(root)
    if choice == 'vector':
        from .vector_memory import VectorMemoryIndex, is_available as vector_available
        ok, reason = vector_available()
        if not ok:
            raise MemoryBackendError(f'LOKY_MEMORY_BACKEND=vector: {reason}')
        model_path = str(os.environ.get('LOKY_VECTOR_EMBED_MODEL_PATH', '')).strip()
        if not model_path:
            raise MemoryBackendError(
                'LOKY_MEMORY_BACKEND=vector يتطلب LOKY_VECTOR_EMBED_MODEL_PATH إلى مجلد ONNX محلي.'
            )
        db_path = os.path.join(str(root), 'lok_data', 'vector_memory.sqlite')
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        engine = VectorMemoryIndex(db_path)
        return _ensure_contract(engine, label='vector')
    if choice == 'mem0':
        from .memory_mem0 import Mem0Memory, is_available as mem0_available
        ok, reason = mem0_available()
        if not ok:
            raise MemoryBackendError(f'LOKY_MEMORY_BACKEND=mem0: {reason}')
        engine = (_mem0_ctor or Mem0Memory)()
        return _ensure_contract(engine, label='mem0')
    if choice == 'graphiti':
        from .memory_graphiti import GraphitiMemory, is_available as graphiti_available
        ok, reason = graphiti_available()
        if not ok:
            raise MemoryBackendError(f'LOKY_MEMORY_BACKEND=graphiti: {reason}')
        engine = (_graphiti_ctor or GraphitiMemory)()
        return _ensure_contract(engine, label='graphiti')
    raise ValueError(
        f"LOKY_MEMORY_BACKEND غير معروف: '{choice}' (المتاح: default، vector، mem0، graphiti)"
    )


def memory_backend_status() -> dict:
    """تشخيص بدون بناء: مين مختار، وهل جاهز — للعرض في الحالة والإعدادات."""
    choice = selected_backend()
    status: dict = {
        'selected': choice or 'default',
        'backend': None,
        'available': True,
        'reason': '',
    }
    if choice in ('', 'default', 'local'):
        status['backend'] = 'SemanticMemory'
        return status
    if choice == 'vector':
        from .vector_memory import is_available as vector_available
        ok, reason = vector_available()
        if not os.environ.get('LOKY_VECTOR_EMBED_MODEL_PATH', '').strip():
            ok, reason = False, 'LOKY_VECTOR_EMBED_MODEL_PATH غير مضبوط إلى نموذج ONNX محلي.'
        status.update(backend='SemanticAdapter(vector)', available=ok, reason=reason)
        return status
    if choice == 'mem0':
        from .memory_mem0 import is_available as mem0_available
        ok, reason = mem0_available()
        status.update(backend='SemanticAdapter(mem0)', available=ok, reason=reason)
        return status
    if choice == 'graphiti':
        from .memory_graphiti import is_available as graphiti_available
        ok, reason = graphiti_available()
        status.update(backend='SemanticAdapter(graphiti)', available=ok, reason=reason)
        return status
    status.update(backend=None, available=False,
                  reason=f"قيمة غير معروفة: '{choice}' (المتاح: default، mem0، graphiti)")
    return status
