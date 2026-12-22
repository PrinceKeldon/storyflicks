// Orbit player core: auto-advance, queue loop, resume, seek/skip/speed.
// The store owns one audio element and survives page navigation, so these
// tests drive it through a fake audio element, not a browser.

import test from "node:test";
import assert from "node:assert/strict";
import {
  SPEEDS,
  createOrbitPlayer,
  orbitOverallProgress,
} from "../src/lib/orbit/player-store.ts";
import { formatClock, toIso8601Duration } from "../src/lib/orbit/time.ts";

class FakeAudio {
  constructor() {
    this.src = "";
    this.currentTime = 0;
    this.duration = Number.NaN;
    this.playbackRate = 1;
    this.preload = "metadata";
    this.paused = true;
    this.playCalls = 0;
    this.listeners = new Map();
    this.rejectPlay = false;
  }

  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type).add(fn);
  }

  removeEventListener(type, fn) {
    this.listeners.get(type)?.delete(fn);
  }

  emit(type) {
    for (const fn of this.listeners.get(type) ?? []) fn();
  }

  play() {
    this.playCalls += 1;
    if (this.rejectPlay) return Promise.reject(new Error("cannot play"));
    this.paused = false;
    this.emit("play");
    return Promise.resolve();
  }

  pause() {
    this.paused = true;
    this.emit("pause");
  }
}

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
    removeItem: (key) => {
      map.delete(key);
    },
  };
}

const queue = {
  id: "audiobook:crossing-ubuntu",
  title: "Crossing Ubuntu",
  subtitle: "Vera",
  artworkUrl: "https://example.invalid/cover.jpg",
  tracks: [
    {
      id: "ch-1",
      title: "Foreword",
      subtitle: "Vera",
      audioUrl: "audio://foreword",
      artworkUrl: "https://example.invalid/cover.jpg",
      durationSeconds: 100,
      kind: "audiobook",
      position: 1,
      total: 3,
    },
    {
      id: "ch-2",
      title: "Chapter 1",
      subtitle: "Vera",
      audioUrl: "audio://chapter-1",
      artworkUrl: "https://example.invalid/cover.jpg",
      durationSeconds: 200,
      kind: "audiobook",
      position: 2,
      total: 3,
    },
    {
      id: "ch-3",
      title: "Chapter 2",
      subtitle: "Vera",
      audioUrl: "audio://chapter-2",
      artworkUrl: "https://example.invalid/cover.jpg",
      durationSeconds: 300,
      kind: "audiobook",
      position: 3,
      total: 3,
    },
  ],
};

function makePlayer() {
  const audio = new FakeAudio();
  const storage = memoryStorage();
  const player = createOrbitPlayer({
    createAudio: () => audio,
    storage,
  });
  return { player, audio, storage };
}

test("loads a queue and plays from chapter 1", () => {
  const { player, audio } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  const state = player.getSnapshot();
  assert.equal(state.queue?.id, queue.id);
  assert.equal(state.currentIndex, 0);
  assert.equal(state.isPlaying, true);
  assert.equal(audio.src, "audio://foreword");
  assert.equal(audio.playCalls, 1);
});

test("auto-advances to the next chapter when one ends, and loops the queue", () => {
  const { player, audio } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  audio.emit("ended");
  assert.equal(player.getSnapshot().currentIndex, 1);
  assert.equal(audio.src, "audio://chapter-1");
  audio.emit("ended");
  assert.equal(player.getSnapshot().currentIndex, 2);
  assert.equal(audio.src, "audio://chapter-2");
  audio.emit("ended");
  assert.equal(player.getSnapshot().currentIndex, 0);
  assert.equal(audio.src, "audio://foreword");
  assert.equal(player.getSnapshot().isPlaying, true);
});

test("next and previous wrap around the queue", () => {
  const { player } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  player.next();
  player.next();
  assert.equal(player.getSnapshot().currentIndex, 2);
  player.next();
  assert.equal(player.getSnapshot().currentIndex, 0);
  player.prev();
  assert.equal(player.getSnapshot().currentIndex, 2);
});

test("previous goes back to the start of the chapter when well into it", () => {
  const { player, audio } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  player.next();
  audio.currentTime = 30;
  audio.emit("timeupdate");
  assert.equal(player.getSnapshot().currentTime, 30);
  player.prev();
  assert.equal(player.getSnapshot().currentIndex, 1);
  assert.equal(player.getSnapshot().currentTime, 0);
});

test("seek, skip and speed", () => {
  const { player, audio } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  audio.duration = 100;
  audio.emit("loadedmetadata");
  assert.equal(player.getSnapshot().duration, 100);
  player.seekTo(30);
  assert.equal(player.getSnapshot().currentTime, 30);
  player.skipBy(15);
  assert.equal(player.getSnapshot().currentTime, 45);
  player.skipBy(-15);
  assert.equal(player.getSnapshot().currentTime, 30);
  assert.ok(SPEEDS.includes(1.5));
  player.setRate(1.5);
  assert.equal(player.getSnapshot().rate, 1.5);
  assert.equal(audio.playbackRate, 1.5);
});

test("remembers where the listener stopped, across player instances", () => {
  const { player, audio, storage } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  player.playTrack(1, 42);
  assert.equal(player.getSnapshot().currentIndex, 1);
  assert.equal(player.getSnapshot().currentTime, 42);
  audio.pause();
  const resume = player.getResume(queue.id);
  assert.deepEqual(
    { trackId: resume?.trackId, seconds: resume?.seconds },
    { trackId: "ch-2", seconds: 42 },
  );

  // A fresh player with the same storage (a new page load) sees it, and
  // can resume from the stored chapter and position.
  const secondAudio = new FakeAudio();
  const second = createOrbitPlayer({ createAudio: () => secondAudio, storage });
  const stored = second.getResume(queue.id);
  assert.equal(stored?.trackId, "ch-2");
  second.loadQueue(queue, { startIndex: 1, startSeconds: stored?.seconds ?? 0 });
  assert.equal(second.getSnapshot().currentIndex, 1);
  assert.equal(second.getSnapshot().currentTime, 42);
  assert.equal(secondAudio.currentTime, 42);
});

test("loading the same queue again does not restart playback", () => {
  const { player, audio } = makePlayer();
  player.loadQueue(queue, { autoplay: true });
  player.playTrack(1);
  const calls = audio.playCalls;
  player.loadQueue(queue, { autoplay: true });
  assert.equal(player.getSnapshot().currentIndex, 1);
  assert.equal(audio.playCalls, calls);
});

test("a failed play surfaces an error instead of pretending to play", async () => {
  const { player, audio } = makePlayer();
  audio.rejectPlay = true;
  player.loadQueue(queue, { autoplay: true });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const state = player.getSnapshot();
  assert.equal(state.isPlaying, false);
  assert.match(state.error ?? "", /could not be played/);
});

test("overall progress spans the whole queue", () => {
  assert.equal(orbitOverallProgress(queue, 0, 0), 0);
  assert.equal(orbitOverallProgress(queue, 1, 50), 0.25);
  assert.equal(orbitOverallProgress(queue, 2, 300), 1);
});

test("clock and ISO 8601 durations", () => {
  assert.equal(formatClock(726), "12:06");
  assert.equal(formatClock(25455), "7:04:15");
  assert.equal(formatClock(45), "0:45");
  assert.equal(formatClock(null), "0:00");
  assert.equal(toIso8601Duration(726), "PT12M6S");
  assert.equal(toIso8601Duration(25455), "PT7H4M15S");
  assert.equal(toIso8601Duration(0), "PT0S");
});
