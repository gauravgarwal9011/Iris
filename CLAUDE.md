# CLAUDE.md — Iris, a live video customer-support agent

Guidance for Claude Code working in this repo.

## What this is

**Iris** is a live, face-to-face customer-support agent. A customer joins a video call in the browser,
talks to a talking-head avatar, and the agent can **see** their camera and shared screen to:

1. hold a live voice conversation (LiveKit + Tavus avatar),
2. answer from a knowledge base of recent orders (function tools over mock data),
3. read an **order ID off a shared screen** with vision, then look it up,
4. answer questions about a **product shown live** on camera or screen.

Stack: **LiveKit Agents (Python 1.5+)** · **Gemini Live** realtime model (native voice + video) ·
**Tavus** avatar (renders the face only) · **Next.js** web client. Order/product data is mock JSON.

## Architecture

```
Browser (Next.js) ⇄ LiveKit Cloud room (SFU) ⇄ Agent worker (Python)
                                                  ├─ Gemini Live over WebSocket (voice + sampled frames)
                                                  ├─ @function_tool: KB lookups + on-demand vision reads
                                                  └─ routes its audio to the Tavus worker,
                                                     which joins as "Iris" and publishes the avatar A/V
```

Tavus runs in **echo mode** = face/voice renderer only. All reasoning, tools, and vision are the
agent's Gemini LLM. Vision has two paths: **ambient** (Gemini auto-receives 1024² sampled frames) and
**on-demand** (a tool grabs a native-resolution frame for reliable small-text reads like order IDs).

## Repo layout

| Path | Purpose |
| --- | --- |
| [agent/agent.py](agent/agent.py) | Worker entrypoint: Gemini Live + Tavus + video sampler |
| [agent/assistant.py](agent/assistant.py) | `SupportAgent` + `@function_tool`s (KB + vision) |
| [agent/kb.py](agent/kb.py) | Pure KB helpers over `data/*.json` (unit-tested, no LiveKit deps) |
| [agent/cache.py](agent/cache.py) | 3-tier product-search cache: exact → normalized → semantic (in front of `search_products`) |
| [agent/vision.py](agent/vision.py) | Track selection by source + native-res OCR via a lazy `google.LLM` |
| [agent/tavus_pal.py](agent/tavus_pal.py) | Optional one-off: create a custom LiveKit-echo Tavus PAL |
| [agent/tests/test_kb.py](agent/tests/test_kb.py), [test_cache.py](agent/tests/test_cache.py) | KB + cache unit tests (stdlib runner or pytest) |
| [data/orders.json](data/orders.json), [data/products.json](data/products.json) | Mock seed data |
| [web/app/api/connection-details/route.ts](web/app/api/connection-details/route.ts) | Mints token + **dispatches the named agent** |
| [web/components/](web/components/) | `SupportRoom`, `AvatarStage`, `Controls`, `Transcript` |

`iris-carousel.pdf` at the root is a generated marketing asset, not part of the app.

## Commands

**Agent** (uses **uv**, not pip — run from `agent/`):
```bash
uv sync                        # install from pyproject.toml
uv run agent.py dev            # run the worker against LiveKit Cloud (real rooms + avatar)
uv run agent.py console --text # local typed test, no mic/room/avatar — best on WSL/headless
uv run tests/test_kb.py        # KB unit tests  (or: uv run pytest tests/)
uv run tavus_pal.py            # optional: create a custom PAL, prints TAVUS_PAL_ID
```

**Web** (run from `web/`):
```bash
npm install
npm run dev        # http://localhost:3000
npm run build      # type-checks + production build
```

## Environment / secrets

Two **separate** `.env.local` files (both git-ignored). Copy from the `.env.example` next to each.

- `agent/.env.local`: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `GOOGLE_API_KEY`,
  `TAVUS_API_KEY`, `TAVUS_FACE_ID`, `TAVUS_PAL_ID` (optional).
- `web/.env.local`: `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `LIVEKIT_URL` (server-side) +
  `NEXT_PUBLIC_LIVEKIT_URL` (the only value exposed to the browser).

## Key conventions & gotchas (learned the hard way — keep these true)

- **Models:** realtime = `google.beta.realtime.RealtimeModel("gemini-2.5-flash-native-audio-preview-12-2025")`;
  on-demand vision = `google.LLM("gemini-3.1-flash-lite", thinking_config=ThinkingConfig(thinking_level="low"))`.
  Use a **2.5 native-audio** model for realtime because we call `generate_reply()`. (`gemini-2.5-flash`
  was retired for new users — a 404 "no longer available to new users" from the vision tool means the
  on-demand model ID needs bumping again; the realtime native-audio model is on a separate deprecation
  track.) Keep the vision model's **thinking low** — the fuller flash models spend 10-25s thinking on a
  high-detail frame and blow past the plugin's connection timeout (surfaces as `APIConnectionError:
  failed ... after 4 attempts`). Gemini 3 uses `thinking_level`, not the older `thinking_budget`.
  `GOOGLE_API_KEY` is the Gemini Developer API path (not Vertex).
- **Load env before local imports.** In [agent/agent.py](agent/agent.py), `load_dotenv(".env.local")`
  must run **before** `from assistant import ...`, or the import chain reads env too early.
- **Vision client is lazy.** `vision.py` builds `google.LLM` on first use, so importing the module never
  requires a key. Don't move it back to module load.
- **Console mode is voice-only.** The avatar can't attach to console's mock room — [agent/agent.py](agent/agent.py)
  guards with `ctx.is_fake_job()` and skips Tavus. On **WSL2 there's no microphone**, so use
  `console --text`. The avatar only appears with a real room (`dev` + web).
- **Tavus PAL model.** `TAVUS_FACE_ID` = the avatar's face (formerly "replica_id"); `TAVUS_PAL_ID` = the
  pipeline config (formerly "persona_id") and is **optional** — omit it and the plugin uses a stock
  LiveKit-echo PAL. `replica_id`/`persona_id` still work as deprecated aliases. `AvatarSession` takes
  `face_id`/`pal_id`; we pass them only if the env var is set.
- **Named-agent dispatch.** `@server.rtc_session(agent_name="support-agent")` disables auto-dispatch, so
  the web token **must** dispatch it via `RoomConfiguration`/`RoomAgentDispatch` (see the token route).
  This string must match on both sides. Missing dispatch = agent/avatar never joins.
- **Vision track selection.** The ambient sampler only watches the *most recently published* video track,
  so the vision tools select explicitly by `track.source` (`SOURCE_SCREENSHARE` vs `SOURCE_CAMERA`).
  Always read small text (order IDs) through the **native-res on-demand tool**, never the 1024² ambient feed.
- **Noise cancellation is NOT enabled.** It's optional — add `noise_cancellation.BVC()` to a
  `RoomInputOptions` in `session.start(...)` if needed (requires the `noise-cancellation` extra). Apply it
  in exactly one place (agent-side preferred).
- **Web env is read at startup.** After editing `web/.env.local`, **restart `npm run dev`**. `Transcript`
  reads `TextStreamData` (`{ text, participantInfo.identity }`) and labels speaker as "You" vs "Iris" by
  comparing to the local participant identity. "End call" uses LiveKit's `DisconnectButton`.

## Environment notes

WSL2 · Node 24 · agent Python via **uv** (uses a managed CPython 3.13 in `agent/.venv`, independent of
system Python). Prefer `uv run ...` over activating the venv manually.
