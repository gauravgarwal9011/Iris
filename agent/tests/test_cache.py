"""Unit tests for the three-tier SearchCache. No network / LiveKit deps.

Run from agent/:
    python tests/test_cache.py        # stdlib runner
    uv run pytest tests/              # or via pytest
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache  # noqa: E402
from cache import SearchCache, normalize_query  # noqa: E402

RESULTS = [{"sku": "SKU-AUD-118", "name": "PulseBuds Pro Earbuds", "price": 149.0}]


async def _fake_embed(text: str):
    """Deterministic 3-dim keyword-bag embedding: [audio, shoe, bag]."""
    t = text.lower()
    audio = sum(w in t for w in ["earbud", "earphone", "headphone", "wireless",
                                 "bluetooth", "anc", "noise", "cancel", "audio", "buds"])
    shoe = sum(w in t for w in ["shoe", "running", "sneaker", "runner"])
    bag = sum(w in t for w in ["backpack", "bag", "pack"])
    return [float(audio), float(shoe), float(bag)]


def test_normalize_stems_and_sorts():
    assert normalize_query("wireless earbuds") == normalize_query("Earbuds, wireless!")
    # stop word dropped, plural stemmed, tokens sorted
    assert normalize_query("the running shoes") == "running shoe"


def test_normalize_equivalent_phrasings():
    assert normalize_query("wireless earbuds") == normalize_query("earbuds wireless")
    # stop words dropped, plurals stemmed
    assert normalize_query("show me the earbuds please") == normalize_query("earbud")


def test_tier0_exact_hit():
    async def run():
        c = SearchCache("t", ttl_seconds=600, enable_semantic=False)
        assert await c.get("PulseBuds") is None
        await c.set("PulseBuds", RESULTS)
        hit = await c.get("PulseBuds")
        assert hit == RESULTS
        assert c.stats["exact"] == 1
    asyncio.run(run())


def test_tier1_normalized_hit():
    async def run():
        c = SearchCache("t", ttl_seconds=600, enable_semantic=False)
        await c.set("wireless earbuds", RESULTS)
        # different exact string, same normalized form
        hit = await c.get("Earbuds, WIRELESS!")
        assert hit == RESULTS
        assert c.stats["normalized"] == 1
    asyncio.run(run())


def test_ttl_expiry():
    async def run():
        c = SearchCache("t", ttl_seconds=-1, enable_semantic=False)  # already expired
        await c.set("earbuds", RESULTS)
        assert await c.get("earbuds") is None
    asyncio.run(run())


def test_tier2_semantic_hit_and_miss():
    async def run():
        c = SearchCache("t", ttl_seconds=600, semantic_threshold=0.9, embed=_fake_embed)
        vec = await c.embed("wireless noise cancelling headphones")
        await c.set("wireless noise cancelling headphones", RESULTS, query_vector=vec)

        # paraphrase: no shared normalized tokens -> tiers 0/1 miss
        assert await c.get("bluetooth earphones with anc") is None
        vec2 = await c.embed("bluetooth earphones with anc")
        sem = await c.get_semantic(vec2)
        assert sem is not None
        results, cosine = sem
        assert results == RESULTS and cosine >= 0.9

        # unrelated query -> below threshold -> no semantic hit
        vec3 = await c.embed("running shoe")
        assert await c.get_semantic(vec3) is None
    asyncio.run(run())


def test_semantic_disabled_without_embedder():
    async def run():
        # no embed fn + no GOOGLE_API_KEY -> embed() returns None, tier 2 off
        os.environ.pop("GOOGLE_API_KEY", None)
        c = SearchCache("t", ttl_seconds=600)
        assert await c.embed("anything") is None
        assert c._sem_disabled is True
    asyncio.run(run())


def test_dead_pointer_cleanup():
    async def run():
        c = SearchCache("t", ttl_seconds=600, semantic_threshold=0.9, embed=_fake_embed)
        vec = await c.embed("wireless earbuds")
        await c.set("wireless earbuds", RESULTS, query_vector=vec)
        # evict the answer row but leave the vector pointer dangling
        c._rows.clear()
        assert await c.get_semantic(vec) is None      # dead pointer -> None
        assert c._vectors == []                        # and cleaned up
    asyncio.run(run())


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failures += 1
                print(f"FAIL {name}: {e}")
            except Exception as e:  # noqa: BLE001
                failures += 1
                print(f"ERROR {name}: {e!r}")
    print(f"\n{'OK' if failures == 0 else f'{failures} FAILED'}")
    sys.exit(1 if failures else 0)
