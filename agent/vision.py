"""On-demand vision helpers.

The realtime model (Gemini Live) already receives ambient sampled frames, but
those are downsampled to 1024x1024 and are unreliable for small text such as an
order ID. These helpers grab a *native-resolution* still from a specific track
(screen share vs camera) and run a dedicated high-detail vision call.
"""

from __future__ import annotations

import logging
from typing import Optional

from google.genai import types
from livekit import rtc
from livekit.agents import ChatContext
from livekit.agents.llm import ImageContent
from livekit.plugins import google

logger = logging.getLogger("support-agent.vision")

# Non-realtime model used only for careful, high-detail reads (OCR-style).
# Built lazily on first use so importing this module never requires an API key —
# the key is only needed once a vision tool actually runs.
_vision_llm: google.LLM | None = None


def _llm() -> google.LLM:
    global _vision_llm
    if _vision_llm is None:
        # gemini-3.1-flash-lite is a GA model available to new users; the older
        # gemini-2.5-flash was retired (404 "no longer available to new users").
        # Keep thinking low so this on-demand OCR read stays ~1-2s and doesn't blow
        # past the plugin's connection timeout — the fuller flash models spend
        # 10-25s "thinking" on a high-detail frame and time the tool call out.
        # (Gemini 3 uses thinking_level, not the older thinking_budget.)
        _vision_llm = google.LLM(
            model="gemini-3.1-flash-lite",
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        )
    return _vision_llm


def find_track(room: rtc.Room, source: rtc.TrackSource.ValueType) -> Optional[rtc.VideoTrack]:
    """Return the first subscribed remote video track matching a source.

    Use rtc.TrackSource.SOURCE_SCREENSHARE for the shared screen and
    rtc.TrackSource.SOURCE_CAMERA for the webcam.
    """
    for participant in room.remote_participants.values():
        for pub in participant.track_publications.values():
            if (
                pub.kind == rtc.TrackKind.KIND_VIDEO
                and pub.source == source
                and pub.track is not None
            ):
                return pub.track  # type: ignore[return-value]
    return None


async def grab_frame(track: rtc.VideoTrack) -> Optional[rtc.VideoFrame]:
    """Pull the freshest frame from a track at its native resolution."""
    stream = rtc.VideoStream(track)
    try:
        async for event in stream:
            return event.frame
    finally:
        await stream.aclose()
    return None


async def _ask(frame: rtc.VideoFrame, prompt: str) -> str:
    """Run a one-shot high-detail vision query against a single frame."""
    ctx = ChatContext()
    ctx.add_message(
        role="user",
        content=[prompt, ImageContent(image=frame, inference_detail="high")],
    )
    parts: list[str] = []
    async for chunk in _llm().chat(chat_ctx=ctx):
        delta = getattr(chunk, "delta", None)
        if delta and delta.content:
            parts.append(delta.content)
    return "".join(parts).strip()


async def read_order_id(frame: rtc.VideoFrame) -> str:
    return await _ask(
        frame,
        "Read ONLY the order ID/number shown on this screen (e.g. 'ORD-10432'). "
        "Reply with just the ID and nothing else. If none is visible, reply 'NONE'.",
    )


async def describe_product(frame: rtc.VideoFrame) -> str:
    return await _ask(
        frame,
        "Describe the product shown: brand/model, any label or model-number text, "
        "color, and notable features. Be concise.",
    )
