"""Knowledge base over the mock seed data in ../data.

Pure functions with no LiveKit/network dependencies so they can be unit-tested
in isolation. The function tools in assistant.py call into these helpers.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any, Optional

_DATA = Path(__file__).resolve().parent.parent / "data"


@functools.lru_cache(maxsize=1)
def _orders() -> dict[str, dict[str, Any]]:
    raw = json.loads((_DATA / "orders.json").read_text())
    return {o["id"].strip().upper(): o for o in raw}


@functools.lru_cache(maxsize=1)
def _products() -> list[dict[str, Any]]:
    return json.loads((_DATA / "products.json").read_text())


def lookup_order(order_id: str) -> Optional[dict[str, Any]]:
    """Return the order record for an ID, or None. Case/whitespace insensitive."""
    if not order_id:
        return None
    return _orders().get(order_id.strip().upper())


def recent_orders(limit: int = 5) -> list[dict[str, Any]]:
    """Return the most recently placed orders (by placed_at, newest first)."""
    orders = sorted(_orders().values(), key=lambda o: o.get("placed_at", ""), reverse=True)
    return orders[:limit]


def orders_for_email(email: str) -> list[dict[str, Any]]:
    """Return all orders belonging to a customer email (newest first)."""
    if not email:
        return []
    key = email.strip().lower()
    matches = [o for o in _orders().values() if o.get("email", "").lower() == key]
    return sorted(matches, key=lambda o: o.get("placed_at", ""), reverse=True)


def get_product(sku: str) -> Optional[dict[str, Any]]:
    """Return the product record for an exact SKU, or None."""
    if not sku:
        return None
    key = sku.strip().upper()
    for p in _products():
        if p["sku"].upper() == key:
            return p
    return None


def search_products(query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Rank the catalog by simple token overlap against name + description."""
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        return []
    scored = []
    for p in _products():
        hay = f"{p['name']} {p['description']} {p['attributes'].get('category', '')}".lower()
        score = sum(t in hay for t in tokens)
        scored.append((score, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for score, p in scored[:limit] if score > 0]
