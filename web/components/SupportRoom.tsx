"use client";

import { LiveKitRoom, RoomAudioRenderer } from "@livekit/components-react";
import { AvatarStage } from "./AvatarStage";
import { Controls } from "./Controls";
import { Transcript } from "./Transcript";

export function SupportRoom({
  serverUrl,
  token,
  onDisconnected,
}: {
  serverUrl: string;
  token: string;
  onDisconnected: () => void;
}) {
  return (
    <LiveKitRoom
      serverUrl={serverUrl}
      token={token}
      connect
      // The agent speaks; we don't publish local audio/video automatically —
      // the user opts in via the Controls buttons.
      audio={false}
      video={false}
      onDisconnected={onDisconnected}
    >
      <div className="stage">
        <div>
          <AvatarStage />
        </div>
        <div className="side">
          <Controls />
          <Transcript />
        </div>
      </div>
      {/* Plays the avatar audio published by the Tavus worker. */}
      <RoomAudioRenderer />
    </LiveKitRoom>
  );
}
