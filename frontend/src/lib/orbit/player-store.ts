// Orbit player core.
//
// The shared player logic for every kind of audio Orbit plays — music,
// audiobooks, podcasts. One module-level store owns the audio element, so
// playback survives client-side navigation: the dock lives in the root
// layout, the story page skin subscribes to the same store, and moving
// between pages never tears the audio down.
//
// The core knows nothing about books, albums or shows. It knows a queue of
// tracks (see ./types), and the same play/pause, seek, skip, speed, queue,
// progress and resume behaviour underneath every skin.
//
// Behaviour, matching the Orbit player on theradiosociety:
// - Persistent: the store (and its audio element) outlives any one page.
// - Auto-next: when a track ends, the next one starts; at the end of the
//   queue it loops back to the first track and keeps playing.
// - Resume: where the listener stopped is kept in localStorage per queue
//   (and, for audiobooks, also saved to the server when signed in — that
//   save lives in the skin, not here).

import { useSyncExternalStore } from "react";
import type { OrbitQueue, OrbitResume, OrbitTrack } from "./types";

export type OrbitPlayerState = {
  queue: OrbitQueue | null;
  /** Index into queue.tracks, -1 when nothing is loaded. */
  currentIndex: number;
  isPlaying: boolean;
  /** Seconds into the current track. */
  currentTime: number;
  /** Seconds of the current track, 0 until its metadata loads. */
  duration: number;
  /** Playback rate, e.g. 1, 1.25, 1.5. */
  rate: number;
  /** Dock minimised state (persisted). */
  minimised: boolean;
  /** Last playback failure, cleared on the next play attempt. */
  error: string | null;
};

export type OrbitPlayerActions = {
  loadQueue: (
    queue: OrbitQueue,
    opts?: { startIndex?: number; startSeconds?: number; autoplay?: boolean },
  ) => void;
  play: () => void;
  pause: () => void;
  toggle: () => void;
  playTrack: (index: number, seconds?: number) => void;
  next: () => void;
  prev: () => void;
  seekTo: (seconds: number) => void;
  skipBy: (seconds: number) => void;
  setRate: (rate: number) => void;
  setMinimised: (minimised: boolean) => void;
};

export type OrbitPlayer = OrbitPlayerActions & {
  getSnapshot: () => OrbitPlayerState;
  subscribe: (onStoreChange: () => void) => () => void;
  getResume: (queueId: string) => OrbitResume | null;
  currentTrack: () => OrbitTrack | null;
};

export const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

export function resumeKey(queueId: string): string {
  return `orbit:resume:${queueId}`;
}

const MINIMISED_KEY = "orbit:dock:minimised";

/** Overall progress across the whole queue, 0..1. Pure, for skins and tests. */
export function orbitOverallProgress(
  queue: OrbitQueue,
  currentIndex: number,
  currentTime: number,
): number {
  if (!queue.tracks.length || currentIndex < 0) return 0;
  const total = queue.tracks.reduce((sum, t) => sum + (t.durationSeconds ?? 0), 0);
  if (total <= 0) return 0;
  const before = queue.tracks
    .slice(0, currentIndex)
    .reduce((sum, t) => sum + (t.durationSeconds ?? 0), 0);
  return Math.min(1, Math.max(0, (before + currentTime) / total));
}

type AudioLike = {
  src: string;
  currentTime: number;
  duration: number;
  playbackRate: number;
  preload: string;
  paused: boolean;
  play: () => Promise<void> | void;
  pause: () => void;
  addEventListener: (type: string, listener: () => void) => void;
  removeEventListener: (type: string, listener: () => void) => void;
};

type StorageLike = {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => void;
  removeItem: (key: string) => void;
};

const memoryStorage = (): StorageLike => {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
    removeItem: (key) => {
      map.delete(key);
    },
  };
};

function defaultStorage(): StorageLike {
  try {
    if (typeof window !== "undefined" && window.localStorage) return window.localStorage;
  } catch {
    // Private mode and friends: fall back to memory, resume just won't persist.
  }
  return memoryStorage();
}

function defaultCreateAudio(): AudioLike {
  if (typeof Audio === "undefined") {
    throw new Error("Audio is not available in this environment.");
  }
  const audio = new Audio();
  audio.preload = "metadata";
  return audio as unknown as AudioLike;
}

export function createOrbitPlayer(deps?: {
  createAudio?: () => AudioLike;
  storage?: StorageLike;
}): OrbitPlayer {
  const createAudio = deps?.createAudio ?? defaultCreateAudio;
  const storage = deps?.storage ?? defaultStorage();
  let audio: AudioLike | null = null;
  const listeners = new Set<() => void>();
  let lastResumeSave = 0;

  let state: OrbitPlayerState = {
    queue: null,
    currentIndex: -1,
    isPlaying: false,
    currentTime: 0,
    duration: 0,
    rate: 1,
    minimised: storage.getItem(MINIMISED_KEY) === "1",
    error: null,
  };

  function emit(next: OrbitPlayerState) {
    state = next;
    listeners.forEach((listener) => listener());
  }

  function patch(partial: Partial<OrbitPlayerState>) {
    emit({ ...state, ...partial });
  }

  function ensureAudio(): AudioLike | null {
    if (audio) return audio;
    try {
      audio = createAudio();
    } catch {
      return null;
    }
    audio.addEventListener("timeupdate", onTimeUpdate);
    audio.addEventListener("loadedmetadata", onLoadedMetadata);
    audio.addEventListener("ended", onEnded);
    audio.addEventListener("play", () => patch({ isPlaying: true, error: null }));
    audio.addEventListener("pause", () => {
      patch({ isPlaying: false });
      saveResume();
    });
    audio.addEventListener("error", () => {
      patch({ isPlaying: false, error: "This chapter could not be played." });
    });
    return audio;
  }

  function onTimeUpdate() {
    if (!audio) return;
    const currentTime = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    patch({ currentTime });
    // Resume is cheap to write but not on every frame: at most every 10s.
    if (Date.now() - lastResumeSave > 10000) saveResume();
  }

  function onLoadedMetadata() {
    if (!audio) return;
    patch({ duration: Number.isFinite(audio.duration) ? audio.duration : 0 });
  }

  function onEnded() {
    // Auto-next, looping the queue: after the last track, back to the first.
    advance(1, true);
  }

  function currentTrack(): OrbitTrack | null {
    if (!state.queue || state.currentIndex < 0) return null;
    return state.queue.tracks[state.currentIndex] ?? null;
  }

  function saveResume() {
    const track = currentTrack();
    if (!state.queue || !track) return;
    lastResumeSave = Date.now();
    try {
      storage.setItem(
        resumeKey(state.queue.id),
        JSON.stringify({
          trackId: track.id,
          seconds: Math.floor(state.currentTime),
          updatedAt: new Date().toISOString(),
        } satisfies OrbitResume),
      );
    } catch {
      // Resume is a nicety; a full or blocked store must never stop playback.
    }
  }

  function getResume(queueId: string): OrbitResume | null {
    try {
      const raw = storage.getItem(resumeKey(queueId));
      if (!raw) return null;
      const parsed = JSON.parse(raw) as OrbitResume;
      if (!parsed || typeof parsed.trackId !== "string") return null;
      if (typeof parsed.seconds !== "number" || parsed.seconds < 0) return null;
      return parsed;
    } catch {
      return null;
    }
  }

  function startTrack(index: number, seconds: number, autoplay: boolean) {
    const track = state.queue?.tracks[index];
    const element = ensureAudio();
    if (!track || !element) return;
    if (element.src !== track.audioUrl) element.src = track.audioUrl;
    element.playbackRate = state.rate;
    element.currentTime = Math.max(0, seconds);
    patch({ currentIndex: index, currentTime: Math.max(0, seconds), error: null });
    if (autoplay) {
      const attempt = element.play();
      if (attempt && typeof attempt.catch === "function") {
        attempt.catch(() => {
          patch({ isPlaying: false, error: "This chapter could not be played." });
        });
      }
    }
  }

  function advance(step: number, autoplay: boolean) {
    if (!state.queue || !state.queue.tracks.length) return;
    const total = state.queue.tracks.length;
    const nextIndex = (((state.currentIndex + step) % total) + total) % total;
    startTrack(nextIndex, 0, autoplay);
  }

  const actions: OrbitPlayerActions = {
    loadQueue(queue, opts) {
      const startIndex = opts?.startIndex ?? 0;
      const startSeconds = opts?.startSeconds ?? 0;
      const autoplay = opts?.autoplay ?? false;
      // Already on this queue: keep the listener where they are.
      if (state.queue && state.queue.id === queue.id && state.currentIndex >= 0) return;
      patch({ queue, currentIndex: -1, currentTime: 0, duration: 0, error: null });
      startTrack(Math.min(Math.max(startIndex, 0), queue.tracks.length - 1), startSeconds, autoplay);
    },

    play() {
      const track = currentTrack();
      const element = ensureAudio();
      if (!track || !element) return;
      if (element.src !== track.audioUrl) element.src = track.audioUrl;
      element.playbackRate = state.rate;
      const attempt = element.play();
      if (attempt && typeof attempt.catch === "function") {
        attempt.catch(() => {
          patch({ isPlaying: false, error: "This chapter could not be played." });
        });
      }
    },

    pause() {
      audio?.pause();
    },

    toggle() {
      if (state.isPlaying) actions.pause();
      else actions.play();
    },

    playTrack(index, seconds = 0) {
      if (!state.queue || index < 0 || index >= state.queue.tracks.length) return;
      startTrack(index, seconds, true);
    },

    next() {
      advance(1, true);
    },

    prev() {
      // Back to the start of the chapter when well into it, else the previous one.
      if (state.currentTime > 5) {
        actions.seekTo(0);
        return;
      }
      advance(-1, true);
    },

    seekTo(seconds) {
      const element = ensureAudio();
      if (!element) return;
      const limit = state.duration || currentTrack()?.durationSeconds || 0;
      element.currentTime = Math.min(Math.max(seconds, 0), limit || seconds);
      patch({ currentTime: element.currentTime });
    },

    skipBy(seconds) {
      actions.seekTo(state.currentTime + seconds);
    },

    setRate(rate) {
      if (audio) audio.playbackRate = rate;
      patch({ rate });
    },

    setMinimised(minimised) {
      try {
        storage.setItem(MINIMISED_KEY, minimised ? "1" : "0");
      } catch {
        // Minimise is a preference; a blocked store must not break playback.
      }
      patch({ minimised });
    },
  };

  return {
    ...actions,
    getSnapshot: () => state,
    subscribe: (onStoreChange) => {
      listeners.add(onStoreChange);
      return () => {
        listeners.delete(onStoreChange);
      };
    },
    getResume,
    currentTrack,
  };
}

// The one shared player for the whole site. Imported by the dock in the
// root layout and by every skin that plays audio; the module lives as long
// as the page session, so playback survives client-side navigation.
export const orbitPlayer = createOrbitPlayer();

export function useOrbitPlayer(): {
  state: OrbitPlayerState;
  actions: OrbitPlayerActions;
  currentTrack: OrbitTrack | null;
} {
  const state = useSyncExternalStore(
    orbitPlayer.subscribe,
    orbitPlayer.getSnapshot,
    orbitPlayer.getSnapshot,
  );
  return { state, actions: orbitPlayer, currentTrack: orbitPlayer.currentTrack() };
}
