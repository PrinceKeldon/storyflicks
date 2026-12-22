// Audiobook data for storyflicks, mapped onto the shared Orbit contract.
//
// The Schema.org Audiobook shape lives in the API (audiobooks table +
// audiobook_chapters, with JSON-LD on the story page). This file is the
// storyflicks layer around it: fetching an audiobook and turning its
// chapters into Orbit tracks (kind "audiobook", narrator as subtitle).
// The Orbit core never sees a chapter — only a track.

import type { OrbitQueue, OrbitTrack } from "./orbit/types";

// Same source as apiBase() in ./stories: the public API base, read from
// the environment. Kept local (rather than imported) so this module stays
// importable from the node test runner, which cannot resolve Next's
// extensionless imports.
function apiBase(): string | null {
  const base = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "");
  return base || null;
}

export type AudiobookChapter = {
  id: string;
  title: string;
  position: number;
  duration_seconds: number;
  audio_url: string | null;
  /** 48 kbps copy for downloading and offline listening. */
  download_url?: string | null;
};

export type AudiobookDownloadPart = {
  part: number;
  label: string;
  url: string | null;
};

export type Audiobook = {
  id: string;
  title: string;
  slug: string;
  narrator?: string | null;
  language?: string | null;
  description?: string | null;
  total_duration_seconds: number;
  ai_disclosure?: "human-made" | "ai-assisted" | "ai-generated" | null;
  cover_url?: string | null;
  /** Whole-book download, split into part zips that fit the upload caps. */
  download_parts?: AudiobookDownloadPart[];
};

export type AudiobookResponse = {
  story: { id: string; slug: string; title: string; author_name?: string | null };
  audiobook: Audiobook;
  chapters: AudiobookChapter[];
};

export async function getAudiobook(slug: string): Promise<AudiobookResponse | null> {
  const base = apiBase();
  if (!base) throw new Error("The STORYFLICKS API is not configured.");

  try {
    const response = await fetch(
      `${base}/stories/${encodeURIComponent(slug)}/audiobook`,
      { next: { revalidate: 60 } },
    );
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(`Audiobook request failed (${response.status}).`);
    return (await response.json()) as AudiobookResponse;
  } catch (error) {
    if (error instanceof Error) throw error;
    throw new Error("The audiobook service is temporarily unavailable.");
  }
}

/** Chapters become Orbit tracks. The book's own metadata stays in the skin. */
export function audiobookToOrbitQueue(response: AudiobookResponse): OrbitQueue {
  const { audiobook, chapters } = response;
  const tracks: OrbitTrack[] = chapters
    .filter((chapter) => chapter.audio_url)
    .map((chapter) => ({
      id: chapter.id,
      title: chapter.title,
      subtitle: audiobook.narrator ?? null,
      audioUrl: chapter.audio_url as string,
      downloadUrl: chapter.download_url ?? null,
      artworkUrl: audiobook.cover_url ?? null,
      durationSeconds: chapter.duration_seconds,
      kind: "audiobook",
      position: chapter.position,
      total: chapters.length,
    }));
  return {
    id: `audiobook:${audiobook.slug}`,
    title: audiobook.title,
    subtitle: audiobook.narrator ?? null,
    artworkUrl: audiobook.cover_url ?? null,
    downloadParts: (audiobook.download_parts ?? [])
      .filter((part) => part.url)
      .map((part) => ({ label: part.label, url: part.url as string })),
    tracks,
  };
}
