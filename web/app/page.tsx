"use client";

import { useCallback, useState } from "react";
import { SupportRoom } from "@/components/SupportRoom";

type ConnectionDetails = {
  serverUrl: string;
  roomName: string;
  participantName: string;
  participantToken: string;
};

export default function Home() {
  const [details, setDetails] = useState<ConnectionDetails | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const connect = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/connection-details");
      if (!res.ok) throw new Error(await res.text());
      setDetails((await res.json()) as ConnectionDetails);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to connect");
    } finally {
      setLoading(false);
    }
  }, []);

  if (details) {
    return (
      <main className="page">
        <SupportRoom
          serverUrl={details.serverUrl}
          token={details.participantToken}
          onDisconnected={() => setDetails(null)}
        />
      </main>
    );
  }

  return (
    <main className="page">
      <h1>Meet Iris</h1>
      <p className="lead">
        Start a live video call with Iris, our AI support agent who can see. Share your screen to look
        up a recent order, or hold a product up to your camera to ask about it.
      </p>
      <button className="primary" onClick={connect} disabled={loading}>
        {loading ? "Connecting…" : "Start support call"}
      </button>
      {error && <p style={{ color: "#ff6b6b" }}>{error}</p>}
    </main>
  );
}
