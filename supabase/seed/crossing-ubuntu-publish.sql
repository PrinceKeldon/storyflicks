-- Crossing Ubuntu — publish the story and its audiobook.
--
-- Run AFTER the 28 mp3s are uploaded and verified (see
-- scripts/upload_crossing_ubuntu_audio.py) and the seed has been applied.
-- Flipping both rows together is what makes the story page, its Audiobook
-- badge and the Orbit player appear in public.

update public.stories
set publication_status = 'published',
    published_at = coalesce(published_at, now()),
    updated_at = now()
where slug = 'crossing-ubuntu';

update public.audiobooks
set status = 'published',
    updated_at = now()
where slug = 'crossing-ubuntu';
