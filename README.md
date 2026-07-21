# Vision Customer-Support Agent

A live, face-to-face customer-support agent. A customer joins a video call, talks to a talking-head
AI avatar, and the agent can **see** the customer's camera and shared screen to:

- hold a natural **live voice conversation** (LiveKit + Tavus avatar),
- answer from a **knowledge base of recently placed orders** (function tools),
- **read an order ID off the customer's shared screen** with vision, then look it up,
- **answer questions about a product shown live** on camera or screen.

## Architecture

```
Customer browser (Next.js)          LiveKit Cloud room            Python agent worker
  mic + camera + screen-share  ───►  (WebRTC SFU)  ◄────────────  LiveKit Agents 1.5
  renders avatar A/V + captions ◄──                 ─ Gemini Live realtime (STT+LLM+TTS+video)
                                                     ─ Tavus AvatarSession (the face)
                                                     ─ @function_tool: KB + on-demand vision
                                       Tavus worker ◄── agent audio ┘ (lip-syncs, publishes avatar A/V)
```

- **Tavus runs in "echo" mode** — it is only the face + voice renderer. All reasoning, tool-calling,
  and vision are handled by the agent's Gemini LLM.
- **Vision has two paths:** ambient (Gemini Live auto-receives sampled 1024×1024 frames) and on-demand
  (a tool grabs a **native-resolution** frame for reliable small-text reads like order IDs).

## Repo layout

| Path | What it is |
| --- | --- |
| `agent/agent.py` | Worker entrypoint: Gemini Live + Tavus + video sampler |
| `agent/assistant.py` | `Agent` subclass + `@function_tool`s (KB + vision) |
| `agent/kb.py` | Knowledge base over the mock data (pure, unit-tested) |
| `agent/cache.py` | 3-tier cache (exact → normalized → semantic) in front of product search |
| `agent/vision.py` | Track selection + native-res OCR / product reads |
| `agent/tavus_pal.py` | Optional one-off script to create a custom LiveKit-echo PAL |
| `agent/tests/test_kb.py`, `test_cache.py` | KB + cache unit tests (no LiveKit/network deps) |
| `data/orders.json`, `data/products.json` | Mock seed data |
| `web/` | Next.js app: token route + room UI (avatar, controls, captions) |

## Prerequisites

- Python 3.10+ and Node 18+
- A **LiveKit Cloud** project (URL + API key/secret) — or a self-hosted server
- A **Gemini Developer API** key (`GOOGLE_API_KEY`)
- A **Tavus** account: API key + a **Face ID** (from the dashboard Face Library)

## Setup

### 1. Agent

This project uses [`uv`](https://docs.astral.sh/uv/) (the package manager LiveKit's own examples use).

```bash
cd agent
uv sync                           # creates .venv and installs from pyproject.toml
cp .env.example .env.local        # fill in the values
```

Fill `agent/.env.local`:

```
LIVEKIT_URL=wss://<project>.livekit.cloud
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
GOOGLE_API_KEY=...
TAVUS_API_KEY=...
TAVUS_FACE_ID=...        # from the Tavus dashboard Face Library ("Copy Face ID")
TAVUS_PAL_ID=            # optional — leave blank to use the stock LiveKit-echo PAL
```

> **Tavus PAL model.** `TAVUS_FACE_ID` is the avatar's face (the artifact formerly
> called a "replica"); `TAVUS_PAL_ID` is the pipeline config (formerly a "persona")
> and is **optional** — omit it and the plugin uses a stock PAL already set up for
> LiveKit echo mode. Want a named, reusable PAL bound to your face? Run
> `uv run tavus_pal.py` and paste the printed id into `TAVUS_PAL_ID`.
Run the worker:

```bash
uv run agent.py dev        # or: uv run agent.py console  (mic-only local test)
```

### 2. Web app

```bash
cd web
npm install
cp .env.example .env.local        # fill in the values
npm run dev                       # http://localhost:3000
```

Fill `web/.env.local` (the LiveKit key/secret stay server-side; only `NEXT_PUBLIC_LIVEKIT_URL` reaches
the browser):

```
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
LIVEKIT_URL=wss://<project>.livekit.cloud
NEXT_PUBLIC_LIVEKIT_URL=wss://<project>.livekit.cloud
```

## How it works — the two flows

**A. Order ID off a shared screen.** The customer shares a screen showing an order page and says "look
up my order." Gemini calls `read_order_id_from_screen`, which grabs a native-resolution screen frame and
OCRs just the ID (`ORD-10432`), then calls `lookup_order`. The status is spoken back through the avatar.

**B. Product on camera.** The customer holds up a product. Gemini describes it from the live frames (or
calls `inspect_product_on_camera` to read a small label), then `search_products` for price/stock.

## Product search cache (3-tier)

`search_products` sits behind a three-tier cache ([agent/cache.py](agent/cache.py)) so repeated and
reworded questions become instant hits — the tiered design used for larger RAG search caches, adapted to
run locally:

| Tier | Catches | How |
| --- | --- | --- |
| **0 — exact** | the identical query | MD5 of the lowercased, stripped query |
| **1 — normalized** | phrasing variants (`"wireless earbuds"` ≈ `"the earbuds, wireless"`) | MD5 of a stop-word-stripped, stemmed, token-sorted form |
| **2 — semantic** | paraphrases with no shared words (`"noise cancelling headphones"` ≈ `"wireless earbuds"`) | cosine similarity over Google `text-embedding-004` embeddings |

- Tiers 0/1 are in-process point lookups with a TTL. Tier 2 keeps a small vector list and, on a hit,
  resolves the answer from the Tier 0/1 row — the vector record is just a **pointer** (stores the
  embedding + the exact key), so answers are never duplicated. Dead pointers are cleaned up on read.
- **Each tier degrades independently.** No `GOOGLE_API_KEY` (or missing SDK / a network error) ⇒ Tier 2
  quietly disables and Tiers 0/1 keep working. Importing the module never needs a key — the embedding
  client is built lazily on first use.
- The tool result carries a `source` field — `cache`, `cache:semantic(0.94)`, or `kb` — so you can see
  which tier answered.
- **Config** lives in `SupportAgent.__init__`: `SearchCache(namespace="products", ttl_seconds=600)`.
  Pass `enable_semantic=False` to skip embeddings entirely. Backends are swappable — point Tiers 0/1 at
  Redis and Tier 2 at a real vector index to make it durable and multi-worker without changing the API.

## Verification / testing

1. **Unit tests:** `cd agent && uv run tests/test_kb.py && uv run tests/test_cache.py` — both must
   print `OK`. *(Already passing.)* Or run everything with pytest: `uv run pytest tests/`.
2. **Agent console:** `uv run agent.py console` — mic loop; say an order ID out loud and confirm
   `lookup_order` answers correctly (no video/avatar needed). **On WSL2 / headless / no-mic machines**
   use `uv run agent.py console --text` to type to Iris instead (no audio device required), or
   `uv run agent.py console --list-devices` to see if a mic is even visible.
3. **Avatar smoke test:** run the worker + `npm run dev`, click **Start support call** → a Tavus face
   should appear within a couple of seconds and greet you as Iris. If it never joins, check
   `TAVUS_FACE_ID` and the named-agent dispatch in `web/app/api/connection-details/route.ts`.
4. **Flow A E2E:** share a screen with an order page, ask to look up the order → the agent reads the ID
   and speaks the correct status. Try a small font to confirm the native-res path beats the ambient one.
5. **Flow B E2E:** enable the camera, hold up a catalog product, ask price/stock → correct SKU + answer.
6. **Captions:** both your speech and the agent's replies appear in the transcript panel.

## Notes & gotchas

- **Face is enough.** With just `TAVUS_FACE_ID` set, the agent uses a stock PAL already in
  `pipeline_mode: "echo"` + `transport_type: "livekit"`. Only run `tavus_pal.py` if you want a custom PAL.
- **Console is voice-only.** `agent.py console` uses a mock room with no real participant, so the Tavus
  avatar can't attach there — the agent detects console mode (`ctx.is_fake_job()`) and skips it by design.
  The avatar appears only with a real room (`agent.py dev` + the web app).
- **Named-agent dispatch.** `agent_name="support-agent"` disables auto-dispatch; the token's
  `RoomConfiguration` pulls the agent into each freshly-minted room. Missing that = no avatar.
- **Small text.** Never read order IDs from the ambient (downsampled) stream — always route through the
  on-demand vision tool, which uses the native-resolution frame.
- **Cost/latency.** `speaking_fps≈1.0`, `silent_fps≈0.2`; full frames are only pulled on tool calls.
