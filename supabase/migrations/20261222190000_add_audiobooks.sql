-- Audiobooks (Schema.org Audiobook, mapped onto storyflicks stories)
--
-- Storyflicks holds its own audiobook tables in its own Supabase project,
-- alongside its stories. An audiobook is the spoken edition of one story:
-- a title, a narrator (readBy), a language, a total duration and ordered
-- chapters, each with its own audio file. This is the standard Schema.org
-- Audiobook shape (name, description, readBy, duration, inLanguage,
-- hasPart chapters), not a copy of any other project's schema.
--
-- Only the AUDIO FILES live elsewhere: in the Santoori / ORBIT Supabase
-- project (ref fmqexveebybpdohmqanx), in the dedicated public
-- `audiobook-audio` bucket created by
-- supabase/orbit-migrations/20261222190000_add_audiobook_audio_bucket.sql.
-- audio_path values in this project are paths inside that Orbit bucket.
-- The API builds their public URLs from ORBIT_SUPABASE_URL.

create table if not exists public.audiobooks (
    id uuid primary key default gen_random_uuid(),
    story_id uuid not null references public.stories (id) on delete cascade,
    title text not null,
    slug text not null,
    narrator text,
    language text not null default 'en',
    description text,
    total_duration_seconds integer not null default 0,
    status text not null default 'draft',
    ai_disclosure text,
    cover_path text,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    constraint audiobooks_story_unique unique (story_id),
    constraint audiobooks_slug_unique unique (slug),
    constraint audiobooks_slug_format check (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
    constraint audiobooks_title_not_empty check (length(trim(title)) > 0),
    constraint audiobooks_status_valid check (status in ('draft', 'published')),
    constraint audiobooks_ai_disclosure_valid check (
        ai_disclosure is null
        or ai_disclosure in ('human-made', 'ai-assisted', 'ai-generated')
    ),
    constraint audiobooks_duration_non_negative check (total_duration_seconds >= 0)
);

comment on table public.audiobooks is 'Spoken editions of stories: one audiobook per story, with ordered audio chapters. Audio files live in the Orbit project bucket; see audio_path on audiobook_chapters.';
comment on column public.audiobooks.narrator is 'Who reads the audiobook (Schema.org readBy).';
comment on column public.audiobooks.ai_disclosure is 'How the narration was made: human-made, ai-assisted or ai-generated.';

create table if not exists public.audiobook_chapters (
    id uuid primary key default gen_random_uuid(),
    audiobook_id uuid not null references public.audiobooks (id) on delete cascade,
    title text not null,
    position integer not null,
    duration_seconds integer not null,
    audio_path text not null,
    transcript text,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    constraint audiobook_chapters_audiobook_position_unique unique (audiobook_id, position),
    constraint audiobook_chapters_title_not_empty check (length(trim(title)) > 0),
    constraint audiobook_chapters_position_range check (position between 1 and 30),
    constraint audiobook_chapters_duration_non_negative check (duration_seconds >= 0),
    constraint audiobook_chapters_audio_path_not_empty check (length(trim(audio_path)) > 0)
);

comment on table public.audiobook_chapters is 'Audio tracks of an audiobook, in listening order. One chapter, one audio file. audio_path is a path inside the Orbit audiobook-audio bucket.';
comment on column public.audiobook_chapters.audio_path is 'Path inside the Orbit project audiobook-audio bucket, e.g. crossing-ubuntu/01_Chapter_01_A_Deadly_Ambush.mp3.';

create index if not exists audiobook_chapters_audiobook_position_idx
    on public.audiobook_chapters (audiobook_id, position);

-- Versioned audio assets (artwork and playback files). Replacing a chapter
-- file or a cover creates a new version instead of overwriting the old one,
-- so a published audiobook never briefly points at a missing file.
create table if not exists public.audiobook_assets (
    id uuid primary key default gen_random_uuid(),
    audiobook_id uuid not null references public.audiobooks (id) on delete cascade,
    audiobook_chapter_id uuid references public.audiobook_chapters (id) on delete cascade,
    asset_kind text not null,
    storage_path text not null,
    version integer not null default 1,
    mime_type text,
    byte_size bigint,
    checksum text,
    upload_status text not null default 'ready',
    uploaded_by uuid,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    constraint audiobook_assets_kind_valid check (
        asset_kind in ('artwork', 'playback_audio', 'preview_audio', 'document')
    ),
    constraint audiobook_assets_version_positive check (version >= 1),
    constraint audiobook_assets_status_valid check (
        upload_status in ('uploading', 'ready', 'failed')
    ),
    constraint audiobook_assets_path_not_empty check (length(trim(storage_path)) > 0)
);

comment on table public.audiobook_assets is 'Versioned audiobook files (artwork, playback audio, previews, documents). storage_path is a path inside the Orbit project audiobook-audio bucket.';

create unique index if not exists audiobook_assets_chapter_kind_version_idx
    on public.audiobook_assets (audiobook_chapter_id, asset_kind, version)
    where audiobook_chapter_id is not null;

create unique index if not exists audiobook_assets_book_kind_version_idx
    on public.audiobook_assets (audiobook_id, asset_kind, version)
    where audiobook_chapter_id is null;

create table if not exists public.listening_progress (
    user_id uuid not null,
    audiobook_chapter_id uuid not null references public.audiobook_chapters (id) on delete cascade,
    progress_percent numeric(5, 2) not null default 0,
    last_position jsonb,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    updated_at timestamp with time zone not null default now(),
    constraint listening_progress_pkey primary key (user_id, audiobook_chapter_id),
    constraint listening_progress_range check (progress_percent >= 0 and progress_percent <= 100)
);

comment on table public.listening_progress is 'Listener progress, position and completion state for each audiobook chapter. Mirrors reading_progress.';

create index if not exists listening_progress_chapter_idx
    on public.listening_progress (audiobook_chapter_id);
create index if not exists listening_progress_user_updated_idx
    on public.listening_progress (user_id, updated_at desc);

-- Keep the audiobook total in step with its chapters, so the player and the
-- Audiobook JSON-LD never have to add it up themselves.
create or replace function public.refresh_audiobook_duration()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  v_audiobook_id uuid;
begin
  v_audiobook_id := coalesce(old.audiobook_id, new.audiobook_id);
  update public.audiobooks
    set total_duration_seconds = (
      select coalesce(sum(duration_seconds), 0)
      from public.audiobook_chapters
      where audiobook_id = v_audiobook_id
    ),
    updated_at = now()
    where id = v_audiobook_id;
  return coalesce(new, old);
end;
$$;

drop trigger if exists audiobook_chapters_refresh_duration on public.audiobook_chapters;
create trigger audiobook_chapters_refresh_duration
  after insert or update of duration_seconds or delete on public.audiobook_chapters
  for each row execute function public.refresh_audiobook_duration();

drop trigger if exists audiobooks_updated_at on public.audiobooks;
create trigger audiobooks_updated_at
  before update on public.audiobooks
  for each row execute function public.set_updated_at();

drop trigger if exists audiobook_chapters_updated_at on public.audiobook_chapters;
create trigger audiobook_chapters_updated_at
  before update on public.audiobook_chapters
  for each row execute function public.set_updated_at();

drop trigger if exists audiobook_assets_updated_at on public.audiobook_assets;
create trigger audiobook_assets_updated_at
  before update on public.audiobook_assets
  for each row execute function public.set_updated_at();

drop trigger if exists listening_progress_updated_at on public.listening_progress;
create trigger listening_progress_updated_at
  before update on public.listening_progress
  for each row execute function public.set_updated_at();

-- Save listening progress. Mirrors save_reading_progress: the caller must be
-- signed in, the percent must be 0-100, and the chapter must belong to a
-- published audiobook. Called only by the API (service role) after it has
-- checked the caller may listen; the RPC re-checks publication itself.
create or replace function public.save_listening_progress(
  p_audiobook_chapter_id uuid,
  p_progress_percent numeric,
  p_last_position jsonb default null
)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_user_id uuid;
  v_progress public.listening_progress%rowtype;
begin
  v_user_id := auth.uid();

  if v_user_id is null then
    raise exception 'Authentication required';
  end if;

  if p_progress_percent is null
     or p_progress_percent < 0
     or p_progress_percent > 100 then
    raise exception 'Progress must be between 0 and 100';
  end if;

  if not exists (
    select 1
    from public.audiobook_chapters c
    join public.audiobooks b on b.id = c.audiobook_id
    where c.id = p_audiobook_chapter_id
      and b.status = 'published'
  ) then
    raise exception 'Audiobook chapter is not published';
  end if;

  insert into public.listening_progress (
    user_id,
    audiobook_chapter_id,
    progress_percent,
    last_position,
    started_at,
    completed_at,
    updated_at
  )
  values (
    v_user_id,
    p_audiobook_chapter_id,
    p_progress_percent,
    p_last_position,
    now(),
    case
      when p_progress_percent = 100 then now()
      else null
    end,
    now()
  )
  on conflict (user_id, audiobook_chapter_id)
  do update set
    progress_percent = excluded.progress_percent,
    last_position = coalesce(
      excluded.last_position,
      public.listening_progress.last_position
    ),
    completed_at = coalesce(
      public.listening_progress.completed_at,
      excluded.completed_at
    ),
    updated_at = now()
  returning * into v_progress;

  return jsonb_build_object(
    'audiobook_chapter_id', v_progress.audiobook_chapter_id,
    'progress_percent', v_progress.progress_percent,
    'last_position', v_progress.last_position,
    'started_at', v_progress.started_at,
    'completed_at', v_progress.completed_at,
    'updated_at', v_progress.updated_at
  );
end;
$$;

revoke all on function public.save_listening_progress(uuid, numeric, jsonb) from public;
grant all on function public.save_listening_progress(uuid, numeric, jsonb) to service_role;
grant all on function public.save_listening_progress(uuid, numeric, jsonb) to authenticated;

-- Row level security. Public reads cover published audiobooks, their
-- chapters and their assets only; nothing is writable from the browser.
-- Listening progress belongs to the signed-in listener alone.
alter table public.audiobooks enable row level security;
alter table public.audiobook_chapters enable row level security;
alter table public.audiobook_assets enable row level security;
alter table public.listening_progress enable row level security;

drop policy if exists audiobooks_public_read on public.audiobooks;
create policy audiobooks_public_read on public.audiobooks
  for select to anon, authenticated
  using (status = 'published');

drop policy if exists audiobook_chapters_public_read on public.audiobook_chapters;
create policy audiobook_chapters_public_read on public.audiobook_chapters
  for select to anon, authenticated
  using (
    exists (
      select 1 from public.audiobooks b
      where b.id = audiobook_chapters.audiobook_id
        and b.status = 'published'
    )
  );

drop policy if exists audiobook_assets_public_read on public.audiobook_assets;
create policy audiobook_assets_public_read on public.audiobook_assets
  for select to anon, authenticated
  using (
    exists (
      select 1 from public.audiobooks b
      where b.id = audiobook_assets.audiobook_id
        and b.status = 'published'
    )
  );

drop policy if exists listening_progress_owner_read on public.listening_progress;
create policy listening_progress_owner_read on public.listening_progress
  for select to authenticated
  using (user_id = auth.uid());

drop policy if exists listening_progress_owner_insert on public.listening_progress;
create policy listening_progress_owner_insert on public.listening_progress
  for insert to authenticated
  with check (user_id = auth.uid());

drop policy if exists listening_progress_owner_update on public.listening_progress;
create policy listening_progress_owner_update on public.listening_progress
  for update to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

drop policy if exists listening_progress_owner_delete on public.listening_progress;
create policy listening_progress_owner_delete on public.listening_progress
  for delete to authenticated
  using (user_id = auth.uid());
