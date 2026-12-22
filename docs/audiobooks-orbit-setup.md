# Audiobooks on storyflicks — Orbit setup

How the audiobook feature is wired, what it needs to go live, and how to
try it out. The code is on branch `audiobook`; nothing here is merged or
deployed to production yet.

## What was built

- **Schema** — `supabase/migrations/20261222190000_add_audiobooks.sql`:
  `audiobooks` (one spoken edition per story: title, slug, narrator as
  Schema.org `readBy`, language, total duration, status draft/published,
  `ai_disclosure`, cover path), `audiobook_chapters` (title, 1-based
  position, duration, `audio_path`, optional transcript),
  `audiobook_assets` (versioned files), `listening_progress` +
  `save_listening_progress` RPC mirroring `save_reading_progress`. RLS:
  public reads cover published audiobooks/chapters/assets only; no direct
  browser writes; progress is owner-only.
- **API** — `app/api/routes/audiobooks.py`: `GET
  /stories/{slug}/audiobook` (published audiobook + chapters with public
  audio URLs; 503 "Audiobook audio is not configured" when the Orbit URL
  is empty), `PUT /audiobooks/chapters/{id}/progress`. `GET /stories`
  adds `has_audiobook` + a slim audiobook summary per item;
  `GET /stories/{slug}` attaches the published audiobook summary.
- **Orbit player core** — `frontend/src/lib/orbit/`: one shared track
  contract (`OrbitTrack`: id, title, subtitle/creator, description,
  audioUrl, artworkUrl, durationSeconds, kind `music | audiobook |
  podcast`, position/total) and a queue, with one store owning the audio
  element: play/pause, seek, ±15s skip, speed, auto-next with queue loop,
  resume in localStorage per queue, persistent across client-side
  navigation. Nothing in the core knows about books, albums or shows.
- **Storyflicks skin** — `frontend/src/components/orbit-player.tsx`:
  the book cover in a circle, the orbit ring as the progress indicator,
  the cover slowly rotating while playing (the ring stays put), play/pause
  in the middle, chapter list with per-chapter play, and the docked
  `OrbitDock` bar (mounted in the root layout, minimisable, keeps playing
  across pages; signed-in listeners also get server-side progress saves).
  No vinyl — that look belongs to music. With no cover yet, a headphones
  mark takes the disc's place.
- **Badges + JSON-LD** — every story card (Discover + search) and the
  story page show an "Audiobook" sign with a headphones mark and the total
  running time when the story has a published audiobook; stories without
  one show nothing new. The story page carries Schema.org Audiobook
  JSON-LD (`name`, `description`, `readBy`, `duration` in ISO 8601,
  `inLanguage`, `image`, `hasPart` chapters with `contentUrl`).

## The two-project split

| Piece | Where it lives |
|---|---|
| Audiobook tables (`audiobooks`, `audiobook_chapters`, `audiobook_assets`, `listening_progress`) | **Storyflicks' own Supabase project**, alongside its stories |
| Audio files (the mp3s) | **Orbit project** (Santoori / ORBIT, ref `fmqexveebybpdohmqanx`), in the new dedicated public bucket `audiobook-audio` — see `supabase/orbit-migrations/20261222190000_add_audiobook_audio_bucket.sql`. Do not reuse the music/artwork/label buckets and do not touch their access policies. |

Storyflicks' API talks to both: its own project for audiobook metadata,
Orbit's for audio storage (public URLs built from `ORBIT_SUPABASE_URL`).

## Environment variables the deployment needs

Backend (Render / wherever the API runs):

| Variable | Value |
|---|---|
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` | Storyflicks project (as today) |
| `ORBIT_SUPABASE_URL` | `https://fmqexveebybpdohmqanx.supabase.co` |
| `ORBIT_SUPABASE_SERVICE_ROLE_KEY` | Orbit project service-role key — **upload script only**, never the API |

Frontend (Vercel):

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | The API base URL (as today) |
| `NEXT_PUBLIC_SITE_URL` | `https://storyflicks.live` (as today) |

The frontend needs no Orbit key: chapter audio URLs are public and are
handed to the browser by the API.

## What is still missing — the one blocked step

There is **no verified Supabase access for either project** from this
environment: no Supabase CLI, no project URL or service-role key in the
shell or in any connector, and no local `.env` for this repo. So the
three live steps below have not been run. Everything else is built,
tested and ready.

What is needed (never in chat — use the secure capture flow or the
Supabase connector connect flow):

1. **Orbit project** (`fmqexveebybpdohmqanx`): a service-role key, so the
   bucket can be created and the 28 mp3s uploaded. Read-only project
   access is not enough — bucket creation and Storage uploads need the
   service key (or the bucket created by hand in the dashboard, plus the
   key for the upload).
2. **Storyflicks project**: its URL + service-role key (or a Management
   API token), so the migration can be applied and the Crossing Ubuntu
   rows created.

## Loading Crossing Ubuntu (once access exists)

All 28 files are local at `~/workspace/user/files/crossing-ubuntu-audiobook/`
(323 MB, manifest total 7:04:15, narrated in Vera's voice). Every file
was verified here: all 28 decode cleanly with ffmpeg and their durations
match the manifest to the second.

1. **Bucket** — apply
   `supabase/orbit-migrations/20261222190000_add_audiobook_audio_bucket.sql`
   in the Orbit project (creates the public `audiobook-audio` bucket,
   64 MiB per file, audio/mpeg + audio/mp4 + audio/x-m4a).
2. **Upload** — from the repo root:
   ```bash
   ORBIT_SUPABASE_URL=https://fmqexveebybpdohmqanx.supabase.co \
   ORBIT_SUPABASE_SERVICE_ROLE_KEY=<orbit service key> \
   python3 scripts/upload_crossing_ubuntu_audio.py
   ```
   Uploads the 28 mp3s to `audiobook-audio/crossing-ubuntu/<file>` and
   verifies each one by fetching its public URL back. Upserts: re-running
   only re-uploads files whose size changed. `--check-only` verifies
   without uploading.
3. **Metadata** — in the storyflicks project, apply
   `supabase/migrations/20261222190000_add_audiobooks.sql`, then
   `supabase/seed/crossing-ubuntu-audiobook.sql` (replace the `OWNER_ID`
   placeholder with the owner's row in `public.profiles` first — see the
   file header; it creates the story + audiobook as drafts with all 28
   chapters).
4. **Publish** — `supabase/seed/crossing-ubuntu-publish.sql` flips the
   story and the audiobook to published together.
5. **Acceptance test** — open the Crossing Ubuntu story in storyflicks,
   press play on the Orbit player, and Chapter 1 plays. The player
   streams from the Orbit bucket; nothing downloads.

## How to try it out

Do not deploy to the production site. Two ways to try the branch:

**Preview deployment (easiest).** Pushing branch `audiobook` to origin
should produce a Vercel preview deployment for the frontend (the project
auto-deploys branches). The preview still needs a running API with the
audiobook endpoints — the production API does not have them yet — so a
preview frontend on its own shows the site but no audiobook. Pair it with
the local API below, or deploy the API from the same branch first.

**Local run (full experience).** From the repo, with the env vars above
set (storyflicks Supabase URL/keys + `ORBIT_SUPABASE_URL`):

```bash
# Terminal 1 — API (from the repo root)
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000

# Terminal 2 — frontend
cd frontend
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev

# Open http://localhost:3000/stories/crossing-ubuntu
```

The story page shows the Audiobook badge and the Orbit player; pressing
play streams Chapter 1 from the Orbit bucket. The docked player stays
visible while browsing, minimises with the chevron, auto-advances to the
next chapter when one ends, and resumes where you stopped.

## Deliberately left out

- **No upload has happened yet** — blocked on the access above; the
  audiobook is empty until the load sequence runs.
- **No cover art for Crossing Ubuntu** — none was supplied; the player
  shows the headphones fallback and the card shows the title text, as
  designed. A cover can be added later (story `cover_path` + audiobook
  `cover_path`).
- **No transcripts** — the chapters table supports them; none exist for
  this narration.
- **No admin UI for audiobooks** — creation is SQL + the upload script
  for now, matching how the first title is loaded. A Creator Studio
  audiobook flow is a separate build.
- **No merge, no deploy** — branch `audiobook` only, off main `070b718`.
