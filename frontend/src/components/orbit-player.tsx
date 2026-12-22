// Orbit player — the storyflicks skin.
//
// The player core lives in ../lib/orbit (one shared track contract and
// queue for music, audiobooks and podcasts). This file is only the
// storyflicks skin around it: the book cover in a circle, the orbit ring
// as the progress indicator, the chapter list, and the docked bar.
//
// The look is storyflicks' own — warm, bookish, the site's paper and mint
// — no vinyl. The cover disc slowly rotates while audio is playing, like
// the record on theradiosociety; the ring stays put as the progress
// indicator and the controls around it never move.

"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import HeadphonesMark from "./headphones-mark";
import { getAccessToken } from "../lib/api-client";
import { apiBase } from "../lib/stories";
import type { AudiobookResponse } from "../lib/audiobook";
import { audiobookToOrbitQueue } from "../lib/audiobook";
import { formatClock } from "../lib/orbit/time";
import {
  SPEEDS,
  orbitOverallProgress,
  orbitPlayer,
  useOrbitPlayer,
} from "../lib/orbit/player-store";
import type { OrbitResume } from "../lib/orbit/types";

const RING_CIRCUMFERENCE = 2 * Math.PI * 47;

/** The cover disc: book cover in a circle, orbit ring around it.
 * The disc rotates while playing; the ring never rotates. With no cover,
 * a headphones mark takes the disc's place. */
function OrbitCoverDisc({
  artworkUrl,
  title,
  progress,
  playing,
  size,
  onToggle,
  toggleLabel,
}: {
  artworkUrl?: string | null;
  title: string;
  progress: number;
  playing: boolean;
  size: "large" | "small";
  onToggle: () => void;
  toggleLabel: string;
}) {
  return (
    <div className={`orbit-disc-wrap orbit-disc-${size}`}>
      <svg viewBox="0 0 100 100" className="orbit-ring" aria-hidden="true">
        <circle cx="50" cy="50" r="47" className="orbit-ring-track" />
        <circle
          cx="50"
          cy="50"
          r="47"
          className="orbit-ring-progress"
          strokeDasharray={RING_CIRCUMFERENCE}
          strokeDashoffset={RING_CIRCUMFERENCE * (1 - Math.min(1, Math.max(0, progress)))}
        />
      </svg>
      <div className={`orbit-disc${playing ? " orbit-disc-spinning" : ""}`}>
        {artworkUrl ? (
          // Plain img, not RemoteImage: the disc spins, and a nested
          // absolutely-positioned image would not spin with it.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={artworkUrl} alt={`${title} cover`} className="orbit-disc-cover" />
        ) : (
          <span className="orbit-disc-fallback" aria-label={`${title} audiobook`}>
            <HeadphonesMark className="orbit-disc-headphones" />
          </span>
        )}
      </div>
      <button
        type="button"
        className="orbit-disc-toggle"
        onClick={onToggle}
        aria-label={toggleLabel}
      >
        {playing ? "❚❚" : "▶"}
      </button>
    </div>
  );
}

/** The audiobook player on a story page: hero, controls, chapter list. */
export function OrbitPlayerSection({ audiobook }: { audiobook: AudiobookResponse }) {
  const { state, actions } = useOrbitPlayer();
  const queue = useMemo(() => audiobookToOrbitQueue(audiobook), [audiobook]);
  const [resume, setResume] = useState<OrbitResume | null>(null);

  // Resume is read from localStorage after mount: reading it during render
  // would differ between server and client and break hydration.
  useEffect(() => {
    setResume(orbitPlayer.getResume(queue.id));
  }, [queue.id]);

  const isThisQueue = state.queue?.id === queue.id;
  const currentIndex = isThisQueue ? state.currentIndex : -1;
  const currentTrack = isThisQueue ? queue.tracks[currentIndex] : null;
  const isPlaying = isThisQueue && state.isPlaying;
  const overall = isThisQueue
    ? orbitOverallProgress(queue, state.currentIndex, state.currentTime)
    : 0;
  const chapterLimit = state.duration || currentTrack?.durationSeconds || 0;
  const chapterProgress = chapterLimit > 0 ? state.currentTime / chapterLimit : 0;

  const resumeIndex = resume
    ? queue.tracks.findIndex((track) => track.id === resume.trackId)
    : -1;
  const resumeTrack = resumeIndex >= 0 ? queue.tracks[resumeIndex] : null;

  function handlePlayAll() {
    if (isThisQueue) {
      actions.toggle();
      return;
    }
    actions.loadQueue(queue, {
      startIndex: Math.max(0, resumeIndex),
      startSeconds: resume?.seconds ?? 0,
      autoplay: true,
    });
  }

  function handleTrackClick(index: number) {
    if (isThisQueue) actions.playTrack(index);
    else actions.loadQueue(queue, { startIndex: index, autoplay: true });
  }

  function cycleSpeed() {
    const at = SPEEDS.indexOf(state.rate);
    actions.setRate(SPEEDS[(at + 1) % SPEEDS.length]);
  }

  function onSeekBarClick(event: React.MouseEvent<HTMLDivElement>) {
    if (!isThisQueue) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    actions.seekTo(ratio * chapterLimit);
  }

  const playLabel = isThisQueue
    ? isPlaying
      ? "Pause"
      : "Resume listening"
    : resumeTrack
      ? `Resume · ${resumeTrack.title} — ${formatClock(resume?.seconds ?? 0)}`
      : "Play the audiobook";

  return (
    <section className="orbit-section" id="audiobook" aria-label="Audiobook player">
      <div className="section-heading">
        <div>
          <p className="eyebrow">LISTEN · AUDIOBOOK</p>
          <h2>
            Listen to the audiobook<span>.</span>
          </h2>
        </div>
        <span className="guide-count">
          {queue.tracks.length} CHAPTERS · {formatClock(audiobook.audiobook.total_duration_seconds).toUpperCase()}
        </span>
      </div>

      <div className="orbit-hero">
        <OrbitCoverDisc
          artworkUrl={queue.artworkUrl}
          title={queue.title}
          progress={overall}
          playing={isPlaying}
          size="large"
          onToggle={handlePlayAll}
          toggleLabel={isPlaying ? "Pause the audiobook" : "Play the audiobook"}
        />
        <div className="orbit-hero-copy">
          <p className="orbit-now-playing">
            {currentTrack
              ? `NOW PLAYING · CHAPTER ${currentTrack.position} OF ${currentTrack.total}`
              : "THE SPOKEN EDITION"}
          </p>
          <h3>{currentTrack ? currentTrack.title : queue.title}</h3>
          {queue.subtitle && <p className="orbit-narrator">Read by {queue.subtitle}</p>}
          {audiobook.audiobook.ai_disclosure === "ai-generated" && (
            <p className="orbit-disclosure">Narrated by an AI voice.</p>
          )}
          <div
            className="orbit-seek"
            role="slider"
            aria-label="Seek within this chapter"
            aria-valuemin={0}
            aria-valuemax={Math.round(chapterLimit)}
            aria-valuenow={Math.floor(state.currentTime)}
            tabIndex={0}
            onClick={onSeekBarClick}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight") actions.skipBy(15);
              if (event.key === "ArrowLeft") actions.skipBy(-15);
            }}
          >
            <span className="orbit-seek-fill" style={{ width: `${chapterProgress * 100}%` }} />
          </div>
          <p className="orbit-times">
            <span>{formatClock(isThisQueue ? state.currentTime : 0)}</span>
            <span>{formatClock(chapterLimit)}</span>
          </p>
          <div className="orbit-controls">
            <button type="button" className="orbit-pill" onClick={() => actions.prev()}>
              ‹ Prev
            </button>
            <button
              type="button"
              className="orbit-round"
              onClick={() => actions.skipBy(-15)}
              aria-label="Back 15 seconds"
            >
              −15s
            </button>
            <button
              type="button"
              className="orbit-round"
              onClick={cycleSpeed}
              aria-label="Playback speed"
            >
              {state.rate}×
            </button>
            <button
              type="button"
              className="orbit-round"
              onClick={() => actions.skipBy(15)}
              aria-label="Forward 15 seconds"
            >
              +15s
            </button>
            <button type="button" className="orbit-pill" onClick={() => actions.next()}>
              Next ›
            </button>
          </div>
          <button type="button" className="primary-button orbit-play-all" onClick={handlePlayAll}>
            {playLabel} <span>{isPlaying ? "❚❚" : "▶"}</span>
          </button>
          {queue.downloadParts && queue.downloadParts.length > 0 ? (
            <>
              <p className="orbit-download-heading">Download the whole book for offline listening</p>
              <div className="orbit-download-parts">
                {queue.downloadParts.map((part) => (
                  <a key={part.label} className="orbit-download-part" href={part.url} download>
                    {part.label} <span>↓</span>
                  </a>
                ))}
              </div>
              <p className="orbit-download-note">48 kbps · about 146 MB in 4 parts · best on WiFi</p>
            </>
          ) : (
            <p className="orbit-download-note">Download any chapter below (↓) to listen offline</p>
          )}
          {state.error && isThisQueue && (
            <p role="alert" className="orbit-error">
              {state.error}
            </p>
          )}
        </div>
      </div>

      <ol className="orbit-tracklist">
        {queue.tracks.map((track, index) => {
          const active = isThisQueue && index === state.currentIndex;
          return (
            <li key={track.id} className={active ? "orbit-track-active" : undefined}>
              <span className="orbit-track-number">{String(track.position).padStart(2, "0")}</span>
              <button
                type="button"
                className="orbit-track-toggle"
                onClick={() => handleTrackClick(index)}
                aria-label={active && isPlaying ? `Pause ${track.title}` : `Play ${track.title}`}
              >
                {active && isPlaying ? "❚❚" : "▶"}
              </button>
              <span className="orbit-track-title">{track.title}</span>
              <span className="orbit-track-duration">{formatClock(track.durationSeconds)}</span>
              {track.downloadUrl && (
                <a
                  className="orbit-track-download"
                  href={track.downloadUrl}
                  download={`${track.title}.mp3`}
                  aria-label={`Download ${track.title} for offline listening`}
                >
                  ↓
                </a>
              )}
              {active && (
                <span className="orbit-track-progress" style={{ width: `${chapterProgress * 100}%` }} />
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** The docked player bar. Mounted once in the root layout, so it stays
 * visible — and keeps playing — while the listener browses storyflicks.
 * Minimisable with the chevron; the choice persists. */
export function OrbitDock() {
  const { state, actions } = useOrbitPlayer();
  const pendingRef = useRef<{ chapterId: string; percent: number; seconds: number } | null>(null);
  const timerRef = useRef<number | null>(null);
  const lastFlushRef = useRef(0);
  const tokenRef = useRef<string | null | undefined>(undefined);

  const track = state.queue && state.currentIndex >= 0 ? state.queue.tracks[state.currentIndex] : null;
  const chapterLimit = state.duration || track?.durationSeconds || 0;
  const chapterProgress = chapterLimit > 0 ? state.currentTime / chapterLimit : 0;
  const overall = state.queue
    ? orbitOverallProgress(state.queue, state.currentIndex, state.currentTime)
    : 0;
  const totalDuration = state.queue
    ? state.queue.tracks.reduce((sum, queueTrack) => sum + (queueTrack.durationSeconds || 0), 0)
    : 0;
  const overallElapsed = overall * totalDuration;
  const [chaptersOpen, setChaptersOpen] = useState(false);
  const activeRowRef = useRef<HTMLLIElement | null>(null);

  // Opening the chapter list jumps to the chapter now playing.
  useEffect(() => {
    if (chaptersOpen) activeRowRef.current?.scrollIntoView({ block: "nearest" });
  }, [chaptersOpen]);

  async function flushProgress() {
    const pending = pendingRef.current;
    pendingRef.current = null;
    if (timerRef.current) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (!pending) return;
    if (tokenRef.current === undefined) {
      try {
        tokenRef.current = await getAccessToken();
      } catch {
        tokenRef.current = null;
      }
    }
    const token = tokenRef.current;
    const apiUrl = apiBase();
    if (!token || !apiUrl) return;
    lastFlushRef.current = Date.now();
    void fetch(`${apiUrl}/audiobooks/chapters/${pending.chapterId}/progress`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        progress_percent: pending.percent,
        last_position: { seconds: pending.seconds },
      }),
      keepalive: true,
    }).catch(() => undefined);
  }

  // Server-side listening progress for signed-in listeners, mirroring the
  // reading room: debounced while playing, flushed on pause and unmount.
  // localStorage resume (in the store) covers signed-out listeners.
  useEffect(() => {
    if (!state.isPlaying || !track || track.kind !== "audiobook") {
      if (!state.isPlaying) void flushProgress();
      return;
    }
    const percent =
      chapterLimit > 0 ? Math.min(100, (state.currentTime / chapterLimit) * 100) : 0;
    pendingRef.current = {
      chapterId: track.id,
      percent,
      seconds: Math.floor(state.currentTime),
    };
    if (Date.now() - lastFlushRef.current > 30000) void flushProgress();
    if (timerRef.current) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => void flushProgress(), 900);
    return () => {
      if (timerRef.current) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.isPlaying, state.currentTime, state.currentIndex, state.queue]);

  useEffect(
    () => () => void flushProgress(),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  if (!state.queue || !track) return null;

  return (
    <div
      className={`orbit-dock${state.minimised ? " orbit-dock-minimised" : ""}`}
      role="region"
      aria-label="Orbit player"
    >
      <div className="orbit-dock-progress" style={{ width: `${overall * 100}%` }} />
      {chaptersOpen && (
        <div className="orbit-dock-chapters" role="region" aria-label="Chapters">
          <div className="orbit-dock-chapters-inner">
            <div className="orbit-dock-chapters-head">
              <p className="orbit-dock-chapters-title">{state.queue.title}</p>
              <p className="orbit-dock-chapters-meta">
                {state.queue.tracks.length} CHAPTERS · {formatClock(totalDuration).toUpperCase()}
              </p>
              {state.queue.downloadParts && state.queue.downloadParts.length > 0 && (
                <div className="orbit-dock-chapters-downloads">
                  {state.queue.downloadParts.map((part) => (
                    <a
                      key={part.label}
                      className="orbit-dock-chapters-download"
                      href={part.url}
                      download
                    >
                      {part.label} ↓
                    </a>
                  ))}
                </div>
              )}
              <button
                type="button"
                className="orbit-dock-chapters-close"
                onClick={() => setChaptersOpen(false)}
                aria-label="Close chapters"
              >
                ✕
              </button>
            </div>
            <div
              className="orbit-dock-overall"
              role="progressbar"
              aria-label="Overall listening progress"
              aria-valuemin={0}
              aria-valuemax={Math.round(totalDuration)}
              aria-valuenow={Math.floor(overallElapsed)}
            >
              <span className="orbit-dock-overall-fill" style={{ width: `${overall * 100}%` }} />
            </div>
            <p className="orbit-dock-overall-times">
              <span>{formatClock(overallElapsed)} listened</span>
              <span>{formatClock(totalDuration)} in total</span>
            </p>
            <ol className="orbit-dock-tracklist">
              {state.queue.tracks.map((queueTrack, index) => {
                const active = index === state.currentIndex;
                return (
                  <li
                    key={queueTrack.id}
                    ref={active ? activeRowRef : undefined}
                    className={active ? "orbit-dock-track-active" : undefined}
                  >
                    <button
                      type="button"
                      className="orbit-dock-track-row"
                      onClick={() => actions.playTrack(index)}
                      aria-label={active && state.isPlaying ? `Pause ${queueTrack.title}` : `Play ${queueTrack.title}`}
                    >
                      <span className="orbit-dock-track-number">{String(queueTrack.position).padStart(2, "0")}</span>
                      <span className="orbit-dock-track-play">{active && state.isPlaying ? "❚❚" : "▶"}</span>
                      <span className="orbit-dock-track-title">{queueTrack.title}</span>
                      <span className="orbit-dock-track-duration">{formatClock(queueTrack.durationSeconds)}</span>
                    </button>
                    {active && (
                      <span className="orbit-dock-track-progress" style={{ width: `${chapterProgress * 100}%` }} />
                    )}
                  </li>
                );
              })}
            </ol>
          </div>
        </div>
      )}
      <div className="orbit-dock-inner">
        <span className="orbit-dock-wordmark">ORBIT PLAYER</span>
        <OrbitCoverDisc
          artworkUrl={track.artworkUrl ?? state.queue.artworkUrl}
          title={track.title}
          progress={chapterProgress}
          playing={false}
          size="small"
          onToggle={() => actions.toggle()}
          toggleLabel={state.isPlaying ? "Pause" : "Play"}
        />
        <div className="orbit-dock-copy">
          <p className="orbit-dock-title">{track.title}</p>
          {!state.minimised && track.subtitle && (
            <p className="orbit-dock-subtitle">{track.subtitle}</p>
          )}
        </div>
        <span className="orbit-dock-counter">
          {track.position} / {track.total}
        </span>
        {!state.minimised && (
          <span className="orbit-dock-times">
            {formatClock(state.currentTime)} / {formatClock(chapterLimit)}
          </span>
        )}
        <button
          type="button"
          className="orbit-dock-round"
          onClick={() => actions.toggle()}
          aria-label={state.isPlaying ? "Pause" : "Play"}
        >
          {state.isPlaying ? "❚❚" : "▶"}
        </button>
        {!state.minimised && (
          <button
            type="button"
            className="orbit-dock-round"
            onClick={() => actions.next()}
            aria-label="Next chapter"
          >
            ›
          </button>
        )}
        {!state.minimised && (
          <button
            type="button"
            className="orbit-dock-round"
            onClick={() => setChaptersOpen(!chaptersOpen)}
            aria-label={chaptersOpen ? "Hide chapters" : "Show chapters"}
            aria-expanded={chaptersOpen}
          >
            ☰
          </button>
        )}
        <button
          type="button"
          className="orbit-dock-chevron"
          onClick={() => actions.setMinimised(!state.minimised)}
          aria-label={state.minimised ? "Expand player" : "Minimise player"}
        >
          {state.minimised ? "⌃" : "⌄"}
        </button>
      </div>
    </div>
  );
}
