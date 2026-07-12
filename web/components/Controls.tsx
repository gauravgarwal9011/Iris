"use client";

import { useState } from "react";
import { DisconnectButton, useLocalParticipant } from "@livekit/components-react";

// Mic / camera / screen-share toggles. The user opts in to each source.
export function Controls() {
  const { localParticipant } = useLocalParticipant();
  const [mic, setMic] = useState(false);
  const [cam, setCam] = useState(false);
  const [screen, setScreen] = useState(false);

  const toggleMic = async () => {
    await localParticipant.setMicrophoneEnabled(!mic);
    setMic(!mic);
  };
  const toggleCam = async () => {
    await localParticipant.setCameraEnabled(!cam);
    setCam(!cam);
  };
  const toggleScreen = async () => {
    await localParticipant.setScreenShareEnabled(!screen);
    setScreen(!screen);
  };

  return (
    <div className="controls">
      <button aria-pressed={mic} onClick={toggleMic}>
        {mic ? "🎙️ Mic on" : "🎙️ Mic off"}
      </button>
      <button aria-pressed={cam} onClick={toggleCam}>
        {cam ? "📷 Camera on" : "📷 Camera off"}
      </button>
      <button aria-pressed={screen} onClick={toggleScreen}>
        {screen ? "🖥️ Sharing screen" : "🖥️ Share screen"}
      </button>
      <DisconnectButton className="end-call">📞 End call</DisconnectButton>
    </div>
  );
}
