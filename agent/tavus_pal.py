"""Optional one-off helper: create a custom Tavus PAL for LiveKit ("echo" mode).

You usually DON'T need this. If you only set TAVUS_FACE_ID, the agent falls back
to a stock PAL that is already configured for LiveKit echo mode. Create your own
PAL only if you want a named, reusable pipeline config bound to your face.

    uv run tavus_pal.py

Requires TAVUS_API_KEY and TAVUS_FACE_ID in the environment (or agent/.env.local).
The payload mirrors what the livekit-plugins-tavus `create_pal` helper sends.
"""

from __future__ import annotations

import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv(".env.local")

API_KEY = os.environ.get("TAVUS_API_KEY")
FACE_ID = os.environ.get("TAVUS_FACE_ID")
if not API_KEY:
    sys.exit("TAVUS_API_KEY is not set. Add it to agent/.env.local or the environment.")
if not FACE_ID:
    sys.exit("TAVUS_FACE_ID is not set. Add your face id to agent/.env.local first.")

payload = {
    "pal_name": "Iris - Vision Support (LiveKit echo)",
    "default_face_id": FACE_ID,
    "pipeline_mode": "echo",
    "layers": {
        "transport": {"transport_type": "livekit"},
    },
}

resp = requests.post(
    "https://tavusapi.com/v2/pals",
    headers={"Content-Type": "application/json", "x-api-key": API_KEY},
    json=payload,
    timeout=30,
)

if not resp.ok:
    sys.exit(f"Tavus API error {resp.status_code}: {resp.text}")

pal_id = resp.json().get("pal_id")
print("Created PAL.")
print(f"  pal_id = {pal_id}")
print("\nAdd this to agent/.env.local:")
print(f"  TAVUS_PAL_ID={pal_id}")
