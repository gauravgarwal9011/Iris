"""The support agent: instructions + function tools (knowledge base + vision)."""

from __future__ import annotations

import logging
from typing import Any

from livekit import rtc
from livekit.agents import Agent, JobContext, RunContext, function_tool

import kb
import vision
from cache import SearchCache

logger = logging.getLogger("support-agent.assistant")

INSTRUCTIONS = (
    "You are Iris, a live video customer-support agent for an online store. Your name is a nod to "
    "the fact that you can SEE — you watch the customer's camera and their shared screen, and you "
    "speak with them in real time. Introduce yourself as Iris if the customer asks who you are.\n\n"
    "Guidelines:\n"
    "- When the customer is screen-sharing an order confirmation or account page, call "
    "read_order_id_from_screen to read the order number reliably (do NOT guess it from the "
    "blurry live view), then call lookup_order with that ID.\n"
    "- When the customer holds up a product to the camera, briefly describe what you see. If "
    "you need to read a small label or model number, call inspect_product_on_camera. Use "
    "search_products to check price and stock.\n"
    "- If the customer only tells you an order ID out loud, call lookup_order directly.\n"
    "- Before an on-demand look ('read_order_id_from_screen' / 'inspect_product_on_camera'), "
    "say a short phrase like 'let me take a closer look' so the pause feels natural.\n"
    "- Keep answers short and conversational — this is spoken aloud. No markdown, lists, or emojis.\n"
    "- Never invent order details or stock numbers; rely on the tools."
)


class SupportAgent(Agent):
    def __init__(self, ctx: JobContext) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self._ctx = ctx
        # Three-tier cache (exact → normalized → semantic) in front of product search.
        self._product_cache = SearchCache(namespace="products", ttl_seconds=600)

    # ---- Knowledge base -------------------------------------------------

    @function_tool()
    async def lookup_order(self, context: RunContext, order_id: str) -> dict[str, Any]:
        """Look up a recently placed order by its order ID.

        Args:
            order_id: The order identifier, e.g. 'ORD-10432'.
        """
        order = kb.lookup_order(order_id)
        if not order:
            return {"error": f"No order found for '{order_id}'. Please double-check the ID."}
        logger.info("lookup_order(%s) -> %s", order_id, order["status"])
        return order

    @function_tool()
    async def find_orders_by_email(self, context: RunContext, email: str) -> dict[str, Any]:
        """List a customer's recent orders by their email address.

        Args:
            email: The customer's email address.
        """
        orders = kb.orders_for_email(email)
        return {"count": len(orders), "orders": orders}

    @function_tool()
    async def search_products(self, context: RunContext, query: str) -> dict[str, Any]:
        """Search the product catalog by name or description for price and stock.

        Args:
            query: A description of the product, e.g. 'blue running shoe' or 'wireless earbuds'.
        """
        cache = self._product_cache
        # Tiers 0/1 — exact + normalized point lookups.
        cached = await cache.get(query)
        if cached is not None:
            return {"matches": cached, "count": len(cached), "source": "cache"}
        # Tier 2 — semantic (paraphrase) match, if embeddings are available.
        vector = await cache.embed(query)
        if vector is not None:
            sem = await cache.get_semantic(vector)
            if sem is not None:
                results, cosine = sem
                return {"matches": results, "count": len(results),
                        "source": f"cache:semantic({cosine:.2f})"}
        # Miss — run the real search and populate all tiers.
        matches = kb.search_products(query, limit=3)
        await cache.set(query, matches, query_vector=vector)
        return {"matches": matches, "count": len(matches), "source": "kb"}

    # ---- Vision (on-demand, native resolution) --------------------------

    @function_tool()
    async def read_order_id_from_screen(self, context: RunContext) -> dict[str, Any]:
        """Read the order ID printed on the customer's SHARED SCREEN at full resolution.
        Use this whenever the customer is screen-sharing an order or confirmation page."""
        track = vision.find_track(self._ctx.room, rtc.TrackSource.SOURCE_SCREENSHARE)
        if track is None:
            return {"error": "No screen share is active. Ask the customer to share their screen."}
        frame = await vision.grab_frame(track)
        if frame is None:
            return {"error": "Could not capture the screen right now. Please try again."}
        text = await vision.read_order_id(frame)
        if not text or text.upper() == "NONE":
            return {"error": "Couldn't find an order ID on the screen."}
        return {"order_id": text}

    @function_tool()
    async def inspect_product_on_camera(self, context: RunContext) -> dict[str, Any]:
        """Capture a high-resolution still from the customer's CAMERA to read a label,
        model number, or fine detail on a product they are holding up."""
        track = vision.find_track(self._ctx.room, rtc.TrackSource.SOURCE_CAMERA)
        if track is None:
            return {"error": "The camera is off. Ask the customer to turn on their camera."}
        frame = await vision.grab_frame(track)
        if frame is None:
            return {"error": "Could not capture the camera right now. Please try again."}
        return {"observation": await vision.describe_product(frame)}
