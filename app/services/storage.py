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
