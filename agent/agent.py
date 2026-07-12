"""Entrypoint for the live video customer-support agent.

Wires together:
  - Gemini Live realtime model (native streaming video + voice)
  - Tavus avatar (renders the talking head from the agent's audio)
  - A cheap ambient video sampler + on-demand native-res vision tools
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

# Load env BEFORE importing local modules or constructing any Google/LiveKit
# clients, so GOOGLE_API_KEY and friends are present at construction time.
load_dotenv(".env.local")

from livekit.agents import (  # noqa: E402
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
    room_io,
)
from livekit.agents.voice import VoiceActivityVideoSampler  # noqa: E402
from livekit.plugins import google, silero, tavus  # noqa: E402

from assistant import SupportAgent  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("support-agent")

server = AgentServer()


def prewarm(proc: JobProcess) -> None:
    # Load VAD once per worker process and reuse across sessions.
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name="support-agent")
async def entrypoint(ctx: JobContext) -> None:
    ctx.log_context_fields = {"room": ctx.room.name}

    session = AgentSession(
        llm=google.beta.realtime.RealtimeModel(
            model="gemini-2.5-flash-native-audio-preview-12-2025",
            voice="Puck",
            proactivity=True,
            enable_affective_dialog=True,
        ),
        vad=ctx.proc.userdata["vad"],
        # Keep continuous sampling cheap; reliable OCR happens on-demand in tools.
        video_sampler=VoiceActivityVideoSampler(speaking_fps=1.0, silent_fps=0.2),
    )

    # 1) Start the avatar first so the face is live before the first words.
    #    Tavus's PAL model: face_id is the avatar's face (formerly "replica_id");
    #    pal_id is the pipeline/behaviour config (formerly "persona_id"). pal_id
    #    is optional — omit it and the plugin uses a stock PAL already set up for
    #    LiveKit echo mode, so a face_id is all you need to get running.
    #
    #    Skip the avatar in `console` mode: that's a local, mic-only loop with a
    #    mock room and no real participant, so the avatar's data-stream output has
    #    nothing to attach to. Console runs Iris voice-only, which is its purpose.
    if ctx.is_fake_job():
        logger.info("console mode — running Iris voice-only (no Tavus avatar)")
    else:
        avatar_kwargs: dict[str, str] = {"avatar_participant_name": "Iris"}
        if os.getenv("TAVUS_FACE_ID"):
            avatar_kwargs["face_id"] = os.environ["TAVUS_FACE_ID"]
        if os.getenv("TAVUS_PAL_ID"):
            avatar_kwargs["pal_id"] = os.environ["TAVUS_PAL_ID"]
        avatar = tavus.AvatarSession(**avatar_kwargs)
        await avatar.start(session, room=ctx.room)
        await avatar.wait_for_join()

    # 2) Start the agent. video_input=True feeds camera/screen frames to Gemini;
    #    the agent's audio is routed to the Tavus worker, which publishes the
    #    synchronized talking-head A/V back into the room.
    await session.start(
        room=ctx.room,
        agent=SupportAgent(ctx=ctx),
        room_options=room_io.RoomOptions(video_input=True),
    )
    await ctx.connect()

    await session.generate_reply(
        instructions=(
            "Greet the customer warmly and introduce yourself as Iris. Mention you can see their "
            "screen and camera, and offer to look up a recent order or answer questions about a "
            "product they show you."
        )
    )


if __name__ == "__main__":
    cli.run_app(server)
