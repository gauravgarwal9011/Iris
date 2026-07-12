import { NextResponse } from "next/server";
import { AccessToken, type VideoGrant } from "livekit-server-sdk";
import { RoomConfiguration, RoomAgentDispatch } from "@livekit/protocol";

// The agent registers with agent_name="support-agent", which disables
// automatic dispatch. We must explicitly dispatch it via the token's
// RoomConfiguration. This fires only when the room is first created — which is
// fine because we mint a fresh room per session.
export const revalidate = 0;

function randomId(prefix: string) {
  return `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
}

export async function GET() {
  const apiKey = process.env.LIVEKIT_API_KEY;
  const apiSecret = process.env.LIVEKIT_API_SECRET;
  const serverUrl = process.env.LIVEKIT_URL;

  if (!apiKey || !apiSecret || !serverUrl) {
    return NextResponse.json(
      { error: "Missing LIVEKIT_API_KEY / LIVEKIT_API_SECRET / LIVEKIT_URL" },
      { status: 500 },
    );
  }

  const roomName = randomId("support");
  const identity = randomId("customer");

  const at = new AccessToken(apiKey, apiSecret, { identity, ttl: "15m" });

  const grant: VideoGrant = {
    room: roomName,
    roomJoin: true,
    canPublish: true,
    canSubscribe: true,
    canPublishData: true,
  };
  at.addGrant(grant);

  // Pull the named agent into this new room.
  at.roomConfig = new RoomConfiguration({
    agents: [new RoomAgentDispatch({ agentName: "support-agent" })],
  });

  return NextResponse.json({
    serverUrl,
    roomName,
    participantName: identity,
    participantToken: await at.toJwt(),
  });
}
