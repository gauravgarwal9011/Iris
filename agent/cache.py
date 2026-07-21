"""Three-tier search-result cache for the product-search tool.

Same tiered design as the Azure-backed `SearchCache` this project was modelled
on, adapted to Iris's local, Google-based stack (no Azure):

Tier 0 — exact hash: point lookup on the raw (lowercased, stripped) query.
Tier 1 — normalized hash: catches phrasing variants that map to the same intent
          ("wireless earbuds" vs "the wireless ear buds") via stop-word removal,
          light stemming, and token sort. Tiers 0/1 are MD5 point lookups in an
          in-process TTL store (the local stand-in for Azure Table Storage).
Tier 2 — semantic (vector similarity): catches paraphrases that share no stems
          ("noise cancelling headphones" vs "wireless earbuds"). Query embeddings
          come from Google (`text-embedding-004`); nearest-neighbour is cosine
          over the in-process vector list. The vector record is a POINTER: it
          stores the embedding + `exact_key` and, on a hit, resolves the answer
          from this cache's own Tier-0/1 row — the answer is never duplicated.

Each tier degrades independently: if embeddings are unavailable (no key / SDK /
error) Tier 2 silently disables and Tiers 0/1 keep working. Importing this module
never needs an API key — the embedding client is built lazily on first use.

Backends are swappable: point the TTL store at Redis and the vector list at a
real ANN index to make this multi-worker and durable, without changing the API.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger("support-agent.cache")

EmbedFn = Callable[[str], Awaitable[Optional[list[float]]]]

_STOP_WORDS = frozenset(
    {
        "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "shall", "can", "am", "i", "me", "my", "we",
        "our", "you", "your", "he", "she", "it", "its", "they", "them", "their",
        "what", "which", "who", "this", "that", "these", "those", "how", "where",
        "when", "why", "in", "on", "at", "to", "for", "of", "with", "by", "from",
        "about", "into", "over", "under", "again", "then", "here", "there", "all",
        "any", "each", "more", "most", "other", "some", "such", "no", "not",
        "only", "same", "so", "than", "too", "very", "just", "now", "get", "and",
        "but", "or", "if", "up", "also", "please", "show", "find", "want", "need",
        "looking", "does", "do", "have", "got", "me",
    }
)

# Light domain stemmer — collapses e-commerce plurals/variants to a common form.
_STEM_MAP = {
    "shoes": "shoe", "sneakers": "shoe", "trainers": "shoe", "runners": "shoe",
    "earbuds": "earbud", "buds": "earbud", "headphones": "earbud",
    "earphones": "earbud", "headphone": "earbud",
    "adapters": "adapter", "chargers": "charger", "charging": "charge",
    "cables": "cable", "lamps": "lamp", "lights": "light", "lighting": "light",
    "backpacks": "backpack", "bags": "bag", "packs": "pack",
    "webcams": "webcam", "cameras": "camera", "cams": "camera",
    "products": "product", "items": "item", "prices": "price", "costs": "cost",
    "wireless": "wireless", "bluetooth": "wireless",
    "sizes": "size", "colors": "color", "colours": "color",
    "batteries": "battery", "watts": "watt", "wattage": "watt",
}


def normalize_query(query: str) -> str:
    """Normalize a query for Tier-1 matching (stop-word removal + stem + sort)."""
    text = re.sub(r"[^\w\s]", " ", (query or "").lower().strip())
    words = [_STEM_MAP.get(w, w) for w in text.split() if w not in _STOP_WORDS]
    seen: set[str] = set()
    unique: list[str] = []
    for w in words:
        if w not in seen:
            seen.add(w)
            unique.append(w)
    unique.sort()
    return " ".join(unique)


def _hash(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class SearchCache:
    """In-process three-tier query→results cache (see module docstring)."""

    def __init__(
        self,
        namespace: str,
        ttl_seconds: int = 600,
        enable_semantic: bool = True,
        semantic_threshold: float = 0.88,
        embed: EmbedFn | None = None,
        embed_model: str = "text-embedding-004",
        max_content_chars: int = 8000,
    ) -> None:
        self._ns = namespace
        self._ttl = ttl_seconds
        self._max_content = max_content_chars
        # Tiers 0/1 — {row_key: (expires_at, payload)}.
        self._rows: dict[str, tuple[datetime, list[dict[str, Any]]]] = {}
        # Tier 2 — pointer records {exact_key, norm_key, vector, expires_at}.
        self._vectors: list[dict[str, Any]] = []
        self._sem_enabled = enable_semantic
        self._sem_threshold = semantic_threshold
        self._sem_disabled = False
        self._embed_fn = embed          # injectable; else the lazy Google embedder
        self._embed_model = embed_model
        self._genai_client: Any = None
        # simple counters, handy for logging / tuning
        self.stats = {"exact": 0, "normalized": 0, "semantic": 0, "miss": 0}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def warmup(self) -> None:
        """Prebuild the embedding client off the critical path (optional)."""
        if self._sem_enabled and self._embed_fn is None:
            await self.embed("warmup")

    async def get(self, query: str) -> list[dict[str, Any]] | None:
        """Tier 0 (exact) then Tier 1 (normalized) point lookups."""
        now = datetime.now(timezone.utc)
        exact_key = _hash(query.lower().strip())
        hit = self._fetch_row(exact_key, now)
        if hit is not None:
            self.stats["exact"] += 1
            logger.debug("cache hit (exact) for %r", query)
            return hit
        norm_key = _hash(normalize_query(query))
        if norm_key != exact_key:
            hit = self._fetch_row(norm_key, now)
            if hit is not None:
                self.stats["normalized"] += 1
                logger.debug("cache hit (normalized) for %r", query)
                return hit
        return None

    async def get_semantic(
        self, query_vector: list[float]
    ) -> tuple[list[dict[str, Any]], float] | None:
        """Tier 2: nearest cached query by cosine similarity, if it clears the
        threshold. Resolves the answer via the pointer's exact_key (Tier 0/1)."""
        if not query_vector:
            return None
        now = datetime.now(timezone.utc)
        best: dict[str, Any] | None = None
        best_cos = 0.0
        for rec in self._vectors:
            if now > rec["expires_at"]:
                continue
            cos = _cosine(query_vector, rec["vector"])
            if cos > best_cos:
                best_cos, best = cos, rec
        if best is None or best_cos < self._sem_threshold:
            return None
        results = self._fetch_row(best["exact_key"], now)
        if results is None:
            # Dead pointer (answer row expired/evicted) — drop it.
            self._vectors = [v for v in self._vectors if v is not best]
            return None
        self.stats["semantic"] += 1
        logger.debug("cache hit (semantic, cos=%.3f)", best_cos)
        return results, best_cos

    async def set(
        self,
        query: str,
        results: list[dict[str, Any]],
        query_vector: list[float] | None = None,
    ) -> None:
        """Write the answer to Tiers 0/1 and, if a vector is given, a Tier-2
        pointer to it. The answer lives ONLY in the Tier 0/1 row."""
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=self._ttl)
        trimmed = [
            {**r, "content": (r.get("content") or "")[: self._max_content]}
            if "content" in r else dict(r)
            for r in results
        ]
        exact_key = _hash(query.lower().strip())
        norm_key = _hash(normalize_query(query))
        for key in {exact_key, norm_key}:
            self._rows[key] = (expires_at, trimmed)
        if self._sem_enabled and query_vector:
            # replace any stale pointer for the same exact_key, then append
            self._vectors = [v for v in self._vectors if v["exact_key"] != exact_key]
            self._vectors.append(
                {
                    "exact_key": exact_key,
                    "norm_key": norm_key,
                    "vector": query_vector,
                    "expires_at": expires_at,
                }
            )
        self._prune(now)
        logger.debug("cached %d results for %r", len(trimmed), query)

    async def embed(self, text: str) -> list[float] | None:
        """Embed text for Tier 2. Uses the injected embed fn, else a lazily-built
        Google `text-embedding-004` client. Disables Tier 2 permanently on any
        failure (missing key/SDK/network) so the caller degrades to Tiers 0/1."""
        if not self._sem_enabled or self._sem_disabled:
            return None
        if self._embed_fn is not None:
            try:
                return await self._embed_fn(text)
            except Exception as e:  # never let caching break the tool
                logger.warning("embed fn failed; disabling semantic tier: %s", e)
                self._sem_disabled = True
                return None
        return await self._google_embed(text)

    async def close(self) -> None:
        self._rows.clear()
        self._vectors.clear()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _fetch_row(self, row_key: str, now: datetime) -> list[dict[str, Any]] | None:
        entry = self._rows.get(row_key)
        if entry is None:
            return None
        expires_at, payload = entry
        if now > expires_at:
            self._rows.pop(row_key, None)
            return None
        return payload

    def _prune(self, now: datetime) -> None:
        expired = [k for k, (exp, _) in self._rows.items() if now > exp]
        for k in expired:
            self._rows.pop(k, None)
        self._vectors = [v for v in self._vectors if now <= v["expires_at"]]

    async def _google_embed(self, text: str) -> list[float] | None:
        if self._genai_client is None:
            key = os.environ.get("GOOGLE_API_KEY")
            if not key:
                logger.warning("GOOGLE_API_KEY not set; semantic (Tier 2) cache disabled")
                self._sem_disabled = True
                return None
            try:
                from google import genai

                self._genai_client = genai.Client(api_key=key)
            except Exception as e:
                logger.warning("google-genai unavailable; semantic tier disabled: %s", e)
                self._sem_disabled = True
                return None
        try:
            resp = await self._genai_client.aio.models.embed_content(
                model=self._embed_model, contents=text
            )
            return list(resp.embeddings[0].values)
        except Exception as e:
            logger.warning("embedding call failed; disabling semantic tier: %s", e)
            self._sem_disabled = True
            return None
