"use client";

import { useLocalParticipant, useTranscriptions } from "@livekit/components-react";

// Live captions for both the customer and Iris. `useTranscriptions` returns
// TextStreamData[] — { text, participantInfo: { identity }, streamInfo }.
// A segment is the customer's if its identity matches the local participant;
// anything else is the agent (Iris).
export function Transcript() {
  const transcriptions = useTranscriptions();
  const { localParticipant } = useLocalParticipant();

  return (
    <ul className="transcript">
      {transcriptions.length === 0 ? (
        <li>
          <span className="who">Transcript</span>
          <div>Say hello to start the conversation…</div>
        </li>
      ) : (
        transcriptions.map((seg, i) => {
          const identity = seg.participantInfo?.identity ?? "";
          const isYou = identity !== "" && identity === localParticipant?.identity;
          return (
            <li key={seg.streamInfo?.id ?? `t-${i}`}>
              <span className="who">{isYou ? "You" : "Iris"}</span>
              <div>{seg.text}</div>
            </li>
          );
        })
      )}
    </ul>
  );
}
