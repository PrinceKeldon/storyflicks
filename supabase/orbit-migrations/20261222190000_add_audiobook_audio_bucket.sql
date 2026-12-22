-- Audiobook audio bucket — ORBIT PROJECT ONLY
--
-- !!! APPLY TO THE SANTOORI / ORBIT PROJECT, NOT TO STORYFLICKS' PROJECT !!!
-- Project: Santoori / ORBIT, ref fmqexveebybpdohmqanx — the same Supabase
-- project where Orbit keeps its buckets (music, artwork, label-*).
-- Apply with the Supabase CLI pointed at that project, e.g.
--   supabase db push --project-ref fmqexveebybpdohmqanx
-- or through the Management API query endpoint.
--
-- Storyflicks' audiobook tables live in storyflicks' own project (see
-- supabase/migrations/20261222190000_add_audiobooks.sql). Only the audio
-- FILES live here: a dedicated public bucket with public playback, like
-- label-public. Do not reuse the music/artwork/label buckets and do not
-- touch their access policies.
--
-- 64 MiB covers the longest chapters (about 40 minutes at 128 kbps is
-- ~38 MB) with headroom.

insert into storage.buckets (
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
)
values (
    'audiobook-audio',
    'audiobook-audio',
    true,
    67108864,
    array['audio/mpeg', 'audio/mp4', 'audio/x-m4a']
)
on conflict (id) do update set
    name = excluded.name,
    public = excluded.public,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;
