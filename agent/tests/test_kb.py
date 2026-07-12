"""Unit tests for the knowledge base. No LiveKit/network dependencies.

Run from the agent/ directory:

    python -m pytest tests/            # if pytest is installed
    python tests/test_kb.py           # plain-stdlib runner (no pytest needed)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import kb  # noqa: E402


def test_lookup_order_exact():
    order = kb.lookup_order("ORD-10432")
    assert order is not None
    assert order["status"] == "shipped"
    assert order["customer"] == "Jordan Rivera"


def test_lookup_order_case_and_whitespace_insensitive():
    assert kb.lookup_order("  ord-10432 ") == kb.lookup_order("ORD-10432")


def test_lookup_order_miss():
    assert kb.lookup_order("ORD-00000") is None
    assert kb.lookup_order("") is None


def test_recent_orders_sorted_newest_first():
    recent = kb.recent_orders(limit=3)
    assert len(recent) == 3
    dates = [o["placed_at"] for o in recent]
    assert dates == sorted(dates, reverse=True)


def test_orders_for_email():
    orders = kb.orders_for_email("PRIYA.NAIR@example.com")  # case-insensitive
    assert len(orders) == 1
    assert orders[0]["id"] == "ORD-10455"


def test_search_products_ranks_matches():
    matches = kb.search_products("wireless earbuds")
    assert matches
    assert matches[0]["sku"] == "SKU-AUD-118"


def test_search_products_no_match():
    assert kb.search_products("submarine") == []


def test_get_product():
    p = kb.get_product("sku-cam-410")
    assert p is not None
    assert p["name"] == "ClearView 4K Webcam"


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
    print(f"\n{'OK' if failures == 0 else f'{failures} FAILED'}")
    sys.exit(1 if failures else 0)
