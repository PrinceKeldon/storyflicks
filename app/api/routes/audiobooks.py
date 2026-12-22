from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, supabase
from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.services.storage import (
    public_audiobook_offline_url,
    public_audiobook_url,
    public_storage_url,
)

router = APIRouter()


def _require_orbit_audio() -> None:
    """Audio files live in the Orbit project; without its URL no chapter
    can play, so say so plainly instead of returning unplayable rows."""
    if not settings.orbit_supabase_url:
        raise HTTPException(
            status_code=503,
            detail="Audiobook audio is not configured.",
        )


async def _published_story_and_audiobook(slug: str):
    stories = await supabase.admin_get(
        "stories",
        {
            "select": "id,slug,title,author_name,cover_path",
            "slug": f"eq.{slug}",
            "publication_status": "eq.published",
            "deleted_at": "is.null",
            "limit": "1",
        },
    )
    if not stories:
        raise HTTPException(status_code=404, detail="Story not found.")

    story = stories[0]
    books = await supabase.admin_get(
        "audiobooks",
        {
            "select": "id,story_id,title,slug,narrator,language,description,total_duration_seconds,status,ai_disclosure,cover_path",
            "story_id": f"eq.{story['id']}",
            "status": "eq.published",
            "limit": "1",
        },
    )
    if not books:
        raise HTTPException(status_code=404, detail="Audiobook not found.")

    return story, books[0]


@router.get("/stories/{slug}/audiobook")
async def get_story_audiobook(
    slug: str = Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=100),
):
    """The published audiobook for a story, with its chapters in order.

    Public, like the story catalogue: only published audiobooks and their
    chapters are ever returned. Chapter audio files are public objects in
    the Orbit project's audiobook-audio bucket.
    """
    _require_orbit_audio()
    story, book = await _published_story_and_audiobook(slug)
    chapters = await supabase.admin_get(
        "audiobook_chapters",
        {
            "select": "id,title,position,duration_seconds,audio_path",
            "audiobook_id": f"eq.{book['id']}",
            "order": "position.asc",
        },
    )

    cover_url = public_storage_url(book.get("cover_path")) or public_storage_url(
        story.get("cover_path")
    )
    return {
        "story": {
            "id": story["id"],
            "slug": story["slug"],
            "title": story["title"],
            "author_name": story.get("author_name"),
        },
        "audiobook": {
            **book,
            "cover_url": cover_url,
            # The whole-book zip is not uploaded yet: the Orbit bucket caps
            # files at 64 MiB and the zip is 146 MB, so the Storage API
            # refuses it. The per-chapter downloads work. Once the bucket
            # limit is raised (SQL: UPDATE storage.buckets SET
            # file_size_limit = 209715200 WHERE id = 'audiobook-audio')
            # and the zip is uploaded, return
            # public_audiobook_download_all_url(slug) here instead.
            "download_all_url": None,
        },
        "chapters": [
            {
                "id": chapter["id"],
                "title": chapter["title"],
                "position": chapter["position"],
                "duration_seconds": chapter["duration_seconds"],
                "audio_url": public_audiobook_url(chapter.get("audio_path")),
                "download_url": public_audiobook_offline_url(chapter.get("audio_path")),
            }
            for chapter in chapters
        ],
    }


class ListeningProgressSubmission(BaseModel):
    progress_percent: float = Field(ge=0, le=100)
    last_position: dict | None = None


@router.put("/audiobooks/chapters/{chapter_id}/progress")
async def save_listening_progress(
    chapter_id: UUID,
    submission: ListeningProgressSubmission,
    user: AuthenticatedUser = Depends(get_current_user),
):
    """Save where a signed-in listener stopped in a chapter.

    Mirrors the reading-progress endpoint: the chapter must belong to a
    published audiobook, and the save itself goes through the
    save_listening_progress RPC under the listener's own token.
    """
    chapters = await supabase.admin_get(
        "audiobook_chapters",
        {
            "select": "id,audiobook_id",
            "id": f"eq.{chapter_id}",
            "limit": "1",
        },
    )
    if not chapters:
        raise HTTPException(status_code=404, detail="Audiobook chapter not found.")

    books = await supabase.admin_get(
        "audiobooks",
        {
            "select": "id",
            "id": f"eq.{chapters[0]['audiobook_id']}",
            "status": "eq.published",
            "limit": "1",
        },
    )
    if not books:
        raise HTTPException(
            status_code=403,
            detail="You cannot save progress for an audiobook that is not published.",
        )

    return await supabase.user_rpc(
        "save_listening_progress",
        {
            "p_audiobook_chapter_id": str(chapter_id),
            "p_progress_percent": submission.progress_percent,
            "p_last_position": submission.last_position,
        },
        user.access_token,
    )
