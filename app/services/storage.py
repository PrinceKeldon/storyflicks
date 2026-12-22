from urllib.parse import quote

from app.core.config import settings


def public_storage_url_for(
    bucket: str, storage_path: str | None, base_url: str | None = None
) -> str | None:
    if not storage_path:
        return None

    encoded_bucket = quote(bucket, safe="")
    path = quote(storage_path, safe="/")
    base = (base_url or settings.supabase_url).rstrip("/")
    return f"{base}/storage/v1/object/public/{encoded_bucket}/{path}"


def public_storage_url(storage_path: str | None) -> str | None:
    return public_storage_url_for(settings.story_assets_bucket, storage_path)


def public_audiobook_url(storage_path: str | None) -> str | None:
    """Public URL for an audiobook chapter file in the Orbit audio bucket.

    The files live in the Santoori / ORBIT project, so the URL is built
    from ORBIT_SUPABASE_URL. Returns None until that is configured, so a
    missing Orbit connection is visible instead of silently wrong.
    """
    if not settings.orbit_supabase_url:
        return None
    return public_storage_url_for(
        settings.audiobook_audio_bucket, storage_path, settings.orbit_supabase_url
    )


def public_audiobook_offline_url(storage_path: str | None) -> str | None:
    """Public URL for the 48 kbps offline copy of a chapter.

    The offline copy lives next to the streaming file, in an `offline/`
    folder under the same book prefix, so the download link is derived
    from the chapter's own audio path. Returns None until Orbit is
    configured, like the streaming URL.
    """
    if not settings.orbit_supabase_url or not storage_path:
        return None
    directory, _, filename = storage_path.rpartition("/")
    offline_path = f"{directory}/offline/{filename}" if directory else f"offline/{filename}"
    return public_storage_url_for(
        settings.audiobook_audio_bucket, offline_path, settings.orbit_supabase_url
    )


def public_audiobook_download_part_url(slug: str, part: int) -> str | None:
    """Public URL for one part zip of the whole-book offline download.

    The book is split into part zips (see the audiobooks route) because
    the Storage API refuses single uploads over about 50 MB, so a single
    whole-book zip cannot be stored in this bucket.
    """
    if not settings.orbit_supabase_url:
        return None
    return public_storage_url_for(
        settings.audiobook_audio_bucket,
        f"{slug}/offline/{slug}-offline-part-{part}.zip",
        settings.orbit_supabase_url,
    )
