"use client";

// The "Audiobook" sign shown on a story wherever it appears: cards,
// search results and the story page. Headphones mark, the word AUDIOBOOK
// and the total running time.
//
// Tapping it PLAYS the audiobook — it does not navigate away. On cards
// (where the whole card is a link to the story) the tap stops at the
// pill: it loads the audiobook's chapters into the Orbit player and
// starts playing, and the docked player appears. On the story page it
// plays the already-loaded audiobook and brings the player section into
// view. Tapping again while it plays pauses it. If the audio cannot be
// loaded, it falls back to the story page, where the player section is.

import { useState } from "react";
import HeadphonesMark from "./headphones-mark";
import { formatClock } from "../lib/orbit/time";
import {
  audiobookToOrbitQueue,
  getAudiobook,
  type AudiobookResponse,
} from "../lib/audiobook";
import { orbitPlayer, useOrbitPlayer } from "../lib/orbit/player-store";

export default function AudiobookBadge({
  slug,
  audiobook,
  totalDurationSeconds,
}: {
  slug: string;
  /** Preloaded audiobook (the story page already fetched it). */
  audiobook?: AudiobookResponse | null;
  totalDurationSeconds?: number | null;
}) {
  const { state, actions } = useOrbitPlayer();
  const [busy, setBusy] = useState(false);

  const seconds = audiobook?.audiobook.total_duration_seconds ?? totalDurationSeconds;
  const label = seconds
    ? `AUDIOBOOK · ${formatClock(seconds).toUpperCase()}`
    : "AUDIOBOOK";

  const queueId = `audiobook:${slug}`;
  const isThisQueue = state.queue?.id === queueId;
  const isPlaying = isThisQueue && state.isPlaying;

  async function play() {
    if (busy) return;
    // Already loaded: just toggle play/pause.
    if (isThisQueue) {
      actions.toggle();
      return;
    }
    setBusy(true);
    try {
      const response = audiobook ?? (await getAudiobook(slug));
      if (!response) throw new Error("Audiobook not found.");
      const queue = audiobookToOrbitQueue(response);
      if (queue.tracks.length === 0) throw new Error("Audiobook has no playable chapters.");
      const resume = orbitPlayer.getResume(queue.id);
      const resumeIndex = resume
        ? queue.tracks.findIndex((track) => track.id === resume.trackId)
        : -1;
      actions.loadQueue(queue, {
        startIndex: Math.max(0, resumeIndex),
        startSeconds: resume?.seconds ?? 0,
        autoplay: true,
      });
      // On the story page, bring the player section into view.
      document
        .getElementById("audiobook")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch {
      // Could not load the audio: fall back to the story page, where the
      // player section is.
      window.location.href = `/stories/${encodeURIComponent(slug)}#audiobook`;
    } finally {
      setBusy(false);
    }
  }

  function handleClick(event: React.MouseEvent) {
    // The pill sits inside a card link on catalogue pages: stop the tap
    // there so it plays instead of navigating.
    event.preventDefault();
    event.stopPropagation();
    void play();
  }

  function handleKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      void play();
    }
  }

  return (
    <span
      className="audiobook-badge"
      role="button"
      tabIndex={0}
      aria-label={isPlaying ? "Pause the audiobook" : "Play the audiobook"}
      aria-disabled={busy}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      <HeadphonesMark className="audiobook-badge-mark" />
      <span>{label}</span>
    </span>
  );
}
