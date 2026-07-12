"use client";

import { useVoiceAssistant, VideoTrack } from "@livekit/components-react";

// Renders the agent (Tavus avatar) participant's talking-head video track.
export function AvatarStage() {
  const { videoTrack, state } = useVoiceAssistant();

  return (
    <div className="avatar-tile">
      {videoTrack ? (
        <VideoTrack trackRef={videoTrack} />
      ) : (
        <span>Connecting to your support agent… ({state})</span>
      )}
    </div>
  );
}
