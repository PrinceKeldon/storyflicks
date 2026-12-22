-- Crossing Ubuntu — first audiobook on storyflicks.
--
-- Creates the story (draft), its audiobook (draft) and all 28 chapters,
-- wired to the mp3s in the Orbit project's `audiobook-audio` bucket under
-- crossing-ubuntu/. Run AFTER the files are uploaded (see
-- scripts/upload_crossing_ubuntu_audio.py), then flip both rows to
-- published with supabase/seed/crossing-ubuntu-publish.sql.
--
-- !!! BEFORE RUNNING: replace the OWNER_ID below with the owner's row in
-- public.profiles in the STORYFLICKS project (not the Orbit project):
--   select id from public.profiles;  -- pick Keldon's row
-- The insert fails on the stories_created_by_fkey foreign key if the
-- placeholder is still in place, so nothing half-loads.
--
-- Idempotent: re-running it updates the same rows (matched on story slug
-- and chapter position) instead of duplicating them. Durations are the
-- manifest seconds (ffprobe-verified to the second); the
-- refresh_audiobook_duration trigger recomputes the audiobook total from
-- the chapters, so the total here is only a starting value — expect 25,457
-- (the rounded per-chapter seconds sum to 2s more than the manifest's
-- 7:04:15, which is a rounding artefact, not a missing file).

with owner as (
    select '00000000-0000-0000-0000-000000000000'::uuid as id -- OWNER_ID: replace
),
story as (
    insert into public.stories (
        slug, title, author_name, tagline, synopsis, genres,
        origin_type, content_format, completion_status,
        publication_status, first_episode_free, created_by, published_at
    )
    select
        'crossing-ubuntu',
        'Crossing Ubuntu',
        'Frank Koine',
        'The migration, told by the animals who make it.',
        'Crossing Ubuntu follows the great wildebeest migration across the Masai Mara, told through the animals living it — Bantu and Chetu among them. A fable about what it means to cross together.',
        array['Fantasy'],
        'previously_published',
        'standalone',
        'completed',
        'draft',
        true,
        (select id from owner),
        null
    on conflict (slug) do update set
        title = excluded.title,
        author_name = excluded.author_name,
        tagline = excluded.tagline,
        synopsis = excluded.synopsis,
        genres = excluded.genres,
        origin_type = excluded.origin_type,
        content_format = excluded.content_format,
        completion_status = excluded.completion_status,
        updated_at = now()
    returning id
),
book as (
    insert into public.audiobooks (
        story_id, title, slug, narrator, language, description,
        total_duration_seconds, status, ai_disclosure, cover_path
    )
    select
        (select id from story),
        'Crossing Ubuntu',
        'crossing-ubuntu',
        'Vera',
        'en',
        'The full audiobook of Crossing Ubuntu, narrated in Vera''s voice — foreword, chapters 1–25, epilogue and afterword.',
        25455,
        'draft',
        'ai-generated',
        null
    on conflict (story_id) do update set
        title = excluded.title,
        slug = excluded.slug,
        narrator = excluded.narrator,
        language = excluded.language,
        description = excluded.description,
        ai_disclosure = excluded.ai_disclosure,
        updated_at = now()
    returning id
)
insert into public.audiobook_chapters (
    audiobook_id, title, position, duration_seconds, audio_path, transcript
)
select
    (select id from book),
    chapter.title,
    chapter.position,
    chapter.duration_seconds,
    'crossing-ubuntu/' || chapter.file,
    null
from (values
    ('Foreword', 1, 243, '00_Foreword.mp3'),
    ('Chapter 1: A Deadly Ambush', 2, 726, '01_Chapter_01_A_Deadly_Ambush.mp3'),
    ('Chapter 2: Chetu', 3, 527, '02_Chapter_02_Chetu.mp3'),
    ('Chapter 3: Bantu', 4, 1256, '03_Chapter_03_Bantu.mp3'),
    ('Chapter 4: Nomad', 5, 1737, '04_Chapter_04_Nomad.mp3'),
    ('Chapter 5: Bonzo', 6, 2411, '05_Chapter_05_Bonzo.mp3'),
    ('Chapter 6: The Cabal', 7, 801, '06_Chapter_06_The_Cabal.mp3'),
    ('Chapter 7: A Risky Affair', 8, 623, '07_Chapter_07_A_Risky_Affair.mp3'),
    ('Chapter 8: A Court of Zebras', 9, 1602, '08_Chapter_08_A_Court_of_Zebras.mp3'),
    ('Chapter 9: Rebellion', 10, 681, '09_Chapter_09_Rebellion.mp3'),
    ('Chapter 10: Reunion', 11, 499, '10_Chapter_10_Reunion.mp3'),
    ('Chapter 11: Chief', 12, 491, '11_Chapter_11_Chief.mp3'),
    ('Chapter 12: The Lair', 13, 679, '12_Chapter_12_The_Lair.mp3'),
    ('Chapter 13: Meeting of Gods', 14, 1132, '13_Chapter_13_Meeting_of_Gods.mp3'),
    ('Chapter 14: King Maker', 15, 1069, '14_Chapter_14_King_Maker.mp3'),
    ('Chapter 15: The Hunt', 16, 902, '15_Chapter_15_The_Hunt.mp3'),
    ('Chapter 16: Sacrifices', 17, 553, '16_Chapter_16_Sacrifices.mp3'),
    ('Chapter 17: Naisi', 18, 391, '17_Chapter_17_Naisi.mp3'),
    ('Chapter 18: Kabur and Jajah', 19, 1273, '18_Chapter_18_Kabur_and_Jajah.mp3'),
    ('Chapter 19: Fahari', 20, 1023, '19_Chapter_19_Fahari.mp3'),
    ('Chapter 20: Allies Part I', 21, 1005, '20_Chapter_20_Allies_Part_I.mp3'),
    ('Chapter 21: Allies Part II', 22, 1374, '21_Chapter_21_Allies_Part_II.mp3'),
    ('Chapter 22: Friends & Foes', 23, 756, '22_Chapter_22_Friends_Foes.mp3'),
    ('Chapter 23: Amari', 24, 1110, '23_Chapter_23_Amari.mp3'),
    ('Chapter 24: Crossing Ubuntu', 25, 1287, '24_Chapter_24_Crossing_Ubuntu.mp3'),
    ('Chapter 25: Time and Chance', 26, 606, '25_Chapter_25_Time_and_Chance.mp3'),
    ('Epilogue', 27, 621, '26_Epilogue.mp3'),
    ('Afterword', 28, 79, '27_Afterword.mp3')
) as chapter (title, position, duration_seconds, file)
on conflict (audiobook_id, position) do update set
    title = excluded.title,
    duration_seconds = excluded.duration_seconds,
    audio_path = excluded.audio_path,
    updated_at = now();
