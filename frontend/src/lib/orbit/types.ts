// Orbit — the shared player contract.
//
// One track contract for every kind of audio Orbit plays: a music track,
// an audiobook chapter, a podcast episode. The player core only knows this
// shape; storyflicks, music and podcast skins map their own data onto it
// and never teach the core about books, albums or shows.

export type OrbitTrackKind = "music" | "audiobook" | "podcast";

export type OrbitTrack = {
  /** Stable id of the track (chapter id, track id, episode id). */
  id: string;
  /** Track title — chapter title, song title, episode title. */
  title: string;
  /** Creator line — narrator, artist, show host. */
  subtitle?: string | null;
  description?: string | null;
  /** Direct URL of the audio file. The browser streams it; nothing downloads. */
  audioUrl: string;
  /** Small copy for downloading and offline listening, when the skin offers one. */
  downloadUrl?: string | null;
  /** Artwork shown as the cover disc. Falls back to a headphones mark. */
  artworkUrl?: string | null;
  /** Length in seconds, when known. */
  durationSeconds?: number | null;
  kind: OrbitTrackKind;
  /** 1-based position inside the queue. */
  position: number;
  /** Number of tracks in the queue. */
  total: number;
};

export type OrbitQueue = {
  /** Stable id for the queue (story slug, album slug, show slug). Used for resume keys. */
  id: string;
  /** Queue title — audiobook title, album title, show title. */
  title: string;
  /** Queue creator line — narrator, artist, host. */
  subtitle?: string | null;
  /** Queue artwork — the book cover, the album art, the show art. */
  artworkUrl?: string | null;
  /** Whole-queue download, split into part zips, when the skin offers one. */
  downloadParts?: { label: string; url: string }[];
  tracks: OrbitTrack[];
};

export type OrbitResume = {
  trackId: string;
  seconds: number;
  updatedAt: string;
};
