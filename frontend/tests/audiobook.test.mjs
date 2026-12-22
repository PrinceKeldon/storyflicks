// Audiobook -> Orbit mapping: chapters become generic Orbit tracks, with
// the book's own metadata kept in the skin, not in the player core.

import test from "node:test";
import assert from "node:assert/strict";
import { audiobookToOrbitQueue } from "../src/lib/audiobook.ts";

const response = {
  story: { id: "story-1", slug: "crossing-ubuntu", title: "Crossing Ubuntu" },
  audiobook: {
    id: "ab-1",
    title: "Crossing Ubuntu",
    slug: "crossing-ubuntu",
    narrator: "Vera",
    language: "en",
    description: "A wildebeest migration, told through the animals.",
    total_duration_seconds: 25455,
    ai_disclosure: "ai-generated",
    cover_url: "https://example.invalid/cover.jpg",
  },
  chapters: [
    {
      id: "c-1",
      title: "Foreword",
      position: 1,
      duration_seconds: 243,
      audio_url: "https://example.invalid/audio/foreword.mp3",
    },
    {
      id: "c-2",
      title: "Chapter 1: A Deadly Ambush",
      position: 2,
      duration_seconds: 726,
      audio_url: "https://example.invalid/audio/chapter-1.mp3",
    },
    {
      id: "c-3",
      title: "Chapter 2",
      position: 3,
      duration_seconds: 900,
      audio_url: null,
    },
  ],
};

test("chapters map onto generic Orbit tracks", () => {
  const queue = audiobookToOrbitQueue(response);
  assert.equal(queue.id, "audiobook:crossing-ubuntu");
  assert.equal(queue.title, "Crossing Ubuntu");
  assert.equal(queue.subtitle, "Vera");
  assert.equal(queue.artworkUrl, "https://example.invalid/cover.jpg");
  // The chapter without an audio file yet is left out of the queue.
  assert.equal(queue.tracks.length, 2);
  const first = queue.tracks[0];
  assert.equal(first.kind, "audiobook");
  assert.equal(first.title, "Foreword");
  assert.equal(first.subtitle, "Vera");
  assert.equal(first.audioUrl, "https://example.invalid/audio/foreword.mp3");
  assert.equal(first.artworkUrl, "https://example.invalid/cover.jpg");
  assert.equal(first.durationSeconds, 243);
  assert.equal(first.position, 1);
  assert.equal(first.total, 3);
  const second = queue.tracks[1];
  assert.equal(second.title, "Chapter 1: A Deadly Ambush");
  assert.equal(second.position, 2);
  assert.equal(second.total, 3);
});
