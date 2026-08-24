"""The single EMBEDDING boundary — the semantic half of the LLM gateway.

Embeddings turn "customer support" ≈ "client service" from an unsolvable
lexical problem into arithmetic. Every caller must survive this module
returning None (test env, no key, provider down): similarity code always
keeps a lexical fallback, so accuracy degrades gracefully instead of failing.

Vectors are cached in Postgres per (model, normalized text) — computed once,
shared by every session. Similarity is computed in Python over small sets."""
from __future__ import annotations

import hashlib
import math
import time

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import EmbeddingCache

MAX_BATCH = 256          # provider request limit guard
MAX_TEXT_LEN = 300
_TIMEOUT = 12

_fail_streak = 0
_rest_until = 0.0


def available() -> bool:
    if settings.app_env == "test":
        return False
    return (settings.embeddings_enabled and bool(settings.litellm_key)
            and time.time() >= _rest_until)


def _note(success: bool) -> None:
    global _fail_streak, _rest_until
    if success:
        _fail_streak = 0
        _rest_until = 0.0
        return
    _fail_streak += 1
    _rest_until = time.time() + min(600, 30 * (2 ** (_fail_streak - 1)))


def _norm(text: str) -> str:
    return " ".join(str(text).lower().split())[:MAX_TEXT_LEN]


def _hash(text: str) -> str:
    return hashlib.sha256(
        f"{settings.litellm_embedding_model}|{text}".encode()).hexdigest()


def embed_map(db: Session, texts: list[str]) -> dict[str, list[float]] | None:
    """{original text -> vector} for every distinct non-empty input, or None
    when embeddings are unavailable. Cache-first; one batched provider call
    for whatever the cache is missing."""
    if not available():
        return None
    wanted = {}
    for t in texts:
        n = _norm(t)
        if n:
            wanted.setdefault(n, []).append(t)
    if not wanted:
        return {}
    hashes = {n: _hash(n) for n in wanted}
    cached = {row.text: row.vector for row in
              db.query(EmbeddingCache)
              .filter(EmbeddingCache.text_hash.in_(list(hashes.values()))).all()}
    missing = [n for n in wanted if n not in cached]
    if missing:
        fetched = _fetch(missing[:MAX_BATCH])
        if fetched is None:
            return None
        for n, vec in fetched.items():
            db.add(EmbeddingCache(text_hash=hashes[n], text=n,
                                  model=settings.litellm_embedding_model, vector=vec))
            cached[n] = vec
        db.flush()
    out = {}
    for n, originals in wanted.items():
        vec = cached.get(n)
        if vec:
            for orig in originals:
                out[orig] = vec
    return out


def _fetch(texts: list[str]) -> dict[str, list[float]] | None:
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            res = client.post(
                f"{settings.litellm_base_url}/embeddings",
                headers={"Authorization": f"Bearer {settings.litellm_key}"},
                json={"model": settings.litellm_embedding_model, "input": texts},
            )
        if res.status_code != 200:
            _note(False)
            return None
        data = res.json().get("data") or []
        if len(data) != len(texts):
            _note(False)
            return None
        _note(True)
        return {texts[d["index"]]: d["embedding"] for d in data
                if isinstance(d.get("embedding"), list)}
    except Exception:
        _note(False)
        return None


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


# Text-embedding cosines live roughly in [~0.2 unrelated, ~1.0 identical];
# this affine map spreads that band over 0..1 so a blended max() with lexical
# similarity compares like with like. A calibration constant, not a judgment.
COSINE_FLOOR = 0.25


def similarity(a_vec: list[float] | None, b_vec: list[float] | None) -> float:
    if not a_vec or not b_vec:
        return 0.0
    return max(0.0, min(1.0, (cosine(a_vec, b_vec) - COSINE_FLOOR) / (1 - COSINE_FLOOR)))
