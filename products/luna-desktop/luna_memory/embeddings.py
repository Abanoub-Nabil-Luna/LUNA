"""loky_embeddings.py — طبقة استرجاع هجينة (معجمي + متجهات) لذاكرة LUNA.

المبدأ الصارم: لا متجهات وهمية. لو مفيش مزود embeddings متاح (مفتاح Gemini
أو OpenAI)، الاسترجاع يفضل معجميًا بحتًا والنتيجة تُعلَّم بـ method='lexical'.
المتجهات تُستخدم فقط لإعادة ترتيب نتائج البحث المعجمي عبر RRF، ولا تُخزَّن
نصوص إضافية خارج ذاكرة المستخدم نفسها. كل النداءات تُسجَّل بعددها لاختبار
الكلفة، والفشل يرجع بلا نتائج dense بدل كسر البحث.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import threading
import urllib.request
from urllib.parse import urlparse
from typing import Any, Callable

RRF_K = 60
MAX_EMBED_ITEMS = 200
CACHE_MAX = 4000


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


def rrf_fuse(rankings: list[list[str]], *, k: int = RRF_K, limit: int = 10) -> list[tuple[str, float]]:
    """دمج عدة قوائم ترتيب (معرفات) عبر Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, item_id in enumerate(ranking):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + position + 1)
    fused = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    return fused[:max(1, min(int(limit), 100))]


class GeminiEmbedder:
    """embeddings عبر Gemini (text-embedding-004). يعيد None عند أي فشل."""

    MODEL = "text-embedding-004"

    def __init__(self, api_key: str | None = None, timeout: float = 10.0):
        self.api_key = str(api_key or os.getenv("GEMINI_API_KEY", "")).strip()
        self.timeout = max(2.0, min(float(timeout), 30.0))
        self.calls = 0

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not self.api_key or not texts:
            return None
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.MODEL}:batchEmbedContents?key={self.api_key}")
        payload = {"requests": [
            {"model": f"models/{self.MODEL}", "content": {"parts": [{"text": str(t)[:8000]}]}}
            for t in texts[:MAX_EMBED_ITEMS]
        ]}
        try:
            request = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "LUNA/1.0"})
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read(8 * 1024 * 1024).decode("utf-8"))
            self.calls += 1
            vectors = [entry.get("values") for entry in data.get("embeddings", [])]
            if len(vectors) != len(payload["requests"]) or any(not v for v in vectors):
                return None
            return vectors
        except Exception:
            return None


class OpenAIEmbedder:
    """embeddings عبر OpenAI (text-embedding-3-small). يعيد None عند أي فشل."""

    MODEL = "text-embedding-3-small"
    ENDPOINT = "https://api.openai.com/v1/embeddings"

    def __init__(self, api_key: str | None = None, timeout: float = 10.0):
        self.api_key = str(api_key or os.getenv("OPENAI_API_KEY", "")).strip()
        self.timeout = max(2.0, min(float(timeout), 30.0))
        self.calls = 0

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not self.api_key or not texts:
            return None
        payload = {"model": self.MODEL, "input": [str(t)[:8000] for t in texts[:MAX_EMBED_ITEMS]]}
        try:
            request = urllib.request.Request(
                self.ENDPOINT, data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.api_key}",
                         "User-Agent": "LUNA/1.0"})
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read(16 * 1024 * 1024).decode("utf-8"))
            self.calls += 1
            rows = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
            vectors = [row.get("embedding") for row in rows]
            if len(vectors) != len(payload["input"]) or any(not v for v in vectors):
                return None
            return vectors
        except Exception:
            return None


class OllamaEmbedder:
    """Local-only Ollama embeddings. Never downloads models or calls remote hosts."""

    local_only = True

    def __init__(self, timeout: float | None = None):
        self.model = str(os.getenv("LOKY_OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")).strip()
        base_url = str(os.getenv("LOKY_OLLAMA_BASE_URL", "http://127.0.0.1:11434")).strip()
        self.endpoint = self._local_endpoint(base_url)
        if timeout is None:
            try:
                timeout = float(os.getenv("LOKY_OLLAMA_EMBED_TIMEOUT", "10"))
            except (TypeError, ValueError):
                timeout = 10.0
        self.timeout = max(2.0, min(float(timeout), 30.0))
        self.calls = 0

    @staticmethod
    def _local_endpoint(base_url: str) -> str:
        """Accept loopback HTTP only; remote embedding endpoints are intentionally blocked."""
        try:
            parsed = urlparse(base_url)
            host = (parsed.hostname or "").lower()
            _ = parsed.port
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = host == "localhost"
            if (parsed.scheme.lower() != "http" or not loopback
                    or parsed.username is not None or parsed.password is not None
                    or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
                return ""
        except (TypeError, ValueError):
            return ""
        return base_url.rstrip("/") + "/api/embed"

    @property
    def available(self) -> bool:
        # Explicit opt-in prevents sending memory text to a local model unexpectedly.
        return (
            os.getenv("LOKY_EMBEDDING_PROVIDER", "auto").strip().lower() == "ollama"
            and bool(self.model)
            and bool(self.endpoint)
        )

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not self.available or not texts:
            return None
        inputs = [str(text)[:8000] for text in texts[:MAX_EMBED_ITEMS]]
        if not inputs:
            return None
        payload = {"model": self.model, "input": inputs}
        try:
            request = urllib.request.Request(
                self.endpoint,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "LUNA/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read(16 * 1024 * 1024).decode("utf-8"))
            raw_vectors = data.get("embeddings") if isinstance(data, dict) else None
            if not isinstance(raw_vectors, list) or len(raw_vectors) != len(inputs):
                return None
            vectors: list[list[float]] = []
            dimension = None
            for raw in raw_vectors:
                if not isinstance(raw, list) or not raw:
                    return None
                vector = [float(value) for value in raw]
                if any(not math.isfinite(value) for value in vector):
                    return None
                if dimension is None:
                    dimension = len(vector)
                elif len(vector) != dimension:
                    return None
                vectors.append(vector)
            self.calls += 1
            return vectors
        except Exception:
            # Preserve the existing lexical-search fallback on local service/model errors.
            return None


def embedder_from_env() -> Any | None:
    """Select an explicitly requested local provider or retain the existing cloud defaults."""
    provider = os.getenv("LOKY_EMBEDDING_PROVIDER", "auto").strip().lower()
    if provider in {"off", "none", "disabled"}:
        return None
    if provider == "ollama":
        embedder = OllamaEmbedder()
        return embedder if embedder.available else None
    if provider == "gemini":
        embedder = GeminiEmbedder()
        return embedder if embedder.available else None
    if provider == "openai":
        embedder = OpenAIEmbedder()
        return embedder if embedder.available else None
    if provider not in {"", "auto"}:
        return None
    # Keep the prior automatic order unchanged for backward compatibility.
    for candidate in (GeminiEmbedder, OpenAIEmbedder):
        embedder = candidate()
        if embedder.available:
            return embedder
    return None

class PrivacyAwareEmbedder:
    """Fail-closed wrapper preventing cloud embeddings while LUNA privacy mode is active.

    Local-only embedders may continue operating in private mode. Cloud providers
    are skipped entirely and the caller receives None, preserving lexical search.
    """
    def __init__(self, embedder: Any, allow_cloud: Callable[[], bool]):
        self.embedder = embedder
        self.allow_cloud = allow_cloud

    @property
    def local_only(self) -> bool:
        return bool(getattr(self.embedder, "local_only", False))

    @property
    def available(self) -> bool:
        if self.local_only:
            return bool(getattr(self.embedder, "available", True))
        try:
            return bool(self.allow_cloud()) and bool(getattr(self.embedder, "available", True))
        except Exception:
            return False

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if self.embedder is None:
            return None
        if not self.local_only:
            try:
                if not self.allow_cloud():
                    return None
            except Exception:
                # Unknown privacy state is treated as private.
                return None
        if not self.available:
            return None
        return self.embedder.embed(texts)


class HybridRetriever:
    """إعادة ترتيب نتائج البحث المعجمي بمتجهات + RRF، مع كاش محدود."""

    def __init__(self, embedder: Any, *, cache: dict[str, list[float]] | None = None):
        self.embedder = embedder
        self.cache = cache if cache is not None else {}
        self._lock = threading.Lock()

    def _cache_key(self, text: str) -> str:
        return hashlib.sha256(str(text).encode("utf-8", "ignore")).hexdigest()[:32]

    def _vector_for(self, item_id: str, text: str) -> list[float] | None:
        key = self._cache_key(text)
        with self._lock:
            if key in self.cache:
                return self.cache[key]
        vector = None
        if self.embedder is not None:
            vectors = self.embedder.embed([text])
            if vectors and vectors[0]:
                vector = vectors[0]
        if vector is not None:
            with self._lock:
                if len(self.cache) >= CACHE_MAX:
                    self.cache.clear()
                self.cache[key] = vector
        return vector

    def rerank(self, query: str, items: list[dict[str, Any]], *, limit: int = 5) -> tuple[list[dict[str, Any]], str]:
        """items: نتائج معجمية مرتبة تحتوي id/text. يعيد (نتائج, method)."""
        lexical_ids = [str(item.get("id")) for item in items if item.get("id") is not None]
        if self.embedder is None or not items:
            return items[:limit], "lexical"
        query_vectors = self.embedder.embed([query])
        if not query_vectors or not query_vectors[0]:
            return items[:limit], "lexical"
        qvec = query_vectors[0]
        dense: list[tuple[str, float]] = []
        for item in items[:MAX_EMBED_ITEMS]:
            text = str(item.get("text", "")) or str(item.get("title", ""))
            vec = self._vector_for(str(item.get("id")), text)
            if vec is not None:
                dense.append((str(item.get("id")), cosine(qvec, vec)))
        if not dense:
            return items[:limit], "lexical"
        dense.sort(key=lambda pair: pair[1], reverse=True)
        dense_ids = [item_id for item_id, score in dense if score > 0.0]
        fused = rrf_fuse([lexical_ids, dense_ids], limit=limit)
        by_id = {str(item.get("id")): item for item in items}
        results = []
        for item_id, score in fused:
            item = dict(by_id.get(item_id, {}))
            item["rrf_score"] = round(score, 6)
            item["dense_rank"] = dense_ids.index(item_id) + 1 if item_id in dense_ids else None
            results.append(item)
        return results, "lexical+dense+rrf"


def attach_embedder(store: Any, embedder: Any) -> HybridRetriever:
    """يربط مسترجعًا هجينًا بمخزن ذاكرة (UnifiedMemoryStore) إذا لم يكن مرتبطًا."""
    retriever = HybridRetriever(embedder)
    store.hybrid = retriever
    return retriever
