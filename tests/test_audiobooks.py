import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi import HTTPException

from app.api.routes import audiobooks, stories
from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.services.storage import (
    public_audiobook_download_part_url,
    public_audiobook_offline_url,
    public_audiobook_url,
)

ORBIT_URL = "https://fmqexveebybpdohmqanx.supabase.co"

STORY_ID = "00000000-0000-0000-0000-000000000001"
BOOK_ID = "00000000-0000-0000-0000-000000000002"
CHAPTER_ID = "00000000-0000-0000-0000-000000000003"


def _story_row():
    return {
        "id": STORY_ID,
        "slug": "crossing-ubuntu",
        "title": "Crossing Ubuntu",
        "author_name": "Frank Koine",
        "cover_path": None,
    }


def _book_row():
    return {
        "id": BOOK_ID,
        "story_id": STORY_ID,
        "title": "Crossing Ubuntu",
        "slug": "crossing-ubuntu",
        "narrator": "Vera",
        "language": "en",
        "description": "The spoken edition.",
        "total_duration_seconds": 25455,
        "status": "published",
        "ai_disclosure": "ai-generated",
        "cover_path": None,
    }


def _chapter_rows():
    return [
        {
            "id": f"00000000-0000-0000-0000-00000000000{i}",
            "title": f"Chapter {i}",
            "position": i,
            "duration_seconds": 600,
            "audio_path": f"crossing-ubuntu/0{i}_Chapter.mp3",
        }
        for i in range(1, 4)
    ]


class AudiobookEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_published_audiobook_with_chapter_audio_urls(self):
        with (
            patch.object(settings, "orbit_supabase_url", ORBIT_URL),
            patch.object(
                audiobooks.supabase,
                "admin_get",
                new=AsyncMock(
                    side_effect=[[_story_row()], [_book_row()], _chapter_rows()]
                ),
            ),
        ):
            result = await audiobooks.get_story_audiobook("crossing-ubuntu")

        self.assertEqual(result["audiobook"]["narrator"], "Vera")
        self.assertEqual(result["audiobook"]["ai_disclosure"], "ai-generated")
        self.assertEqual(len(result["chapters"]), 3)
        self.assertEqual(result["chapters"][0]["position"], 1)
        self.assertTrue(
            result["chapters"][0]["audio_url"].endswith(
                "/storage/v1/object/public/audiobook-audio/crossing-ubuntu/01_Chapter.mp3"
            )
        )
        self.assertTrue(
            result["chapters"][0]["audio_url"].startswith(ORBIT_URL)
        )
        self.assertTrue(
            result["chapters"][0]["download_url"].endswith(
                "/storage/v1/object/public/audiobook-audio/crossing-ubuntu/offline/01_Chapter.mp3"
            )
        )
        # The whole-book download is split into part zips, each under
        # 45 MB, because the Storage API refuses larger single uploads.
        parts = result["audiobook"]["download_parts"]
        self.assertEqual(len(parts), 4)
        self.assertEqual(parts[0]["label"], "Part 1 · Foreword to Bonzo")
        self.assertTrue(
            parts[0]["url"].endswith(
                "/storage/v1/object/public/audiobook-audio/crossing-ubuntu/offline/crossing-ubuntu-offline-part-1.zip"
            )
        )
        self.assertEqual(result["story"]["slug"], "crossing-ubuntu")

    async def test_audiobook_endpoint_is_unavailable_without_orbit_configured(self):
        with patch.object(settings, "orbit_supabase_url", ""):
            with self.assertRaises(HTTPException) as raised:
                await audiobooks.get_story_audiobook("crossing-ubuntu")
        self.assertEqual(raised.exception.status_code, 503)

    async def test_missing_story_is_a_404(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL), patch.object(
            audiobooks.supabase, "admin_get", new=AsyncMock(return_value=[])
        ):
            with self.assertRaises(HTTPException) as raised:
                await audiobooks.get_story_audiobook("no-such-story")
        self.assertEqual(raised.exception.status_code, 404)

    async def test_story_without_a_published_audiobook_is_a_404(self):
        with (
            patch.object(settings, "orbit_supabase_url", ORBIT_URL),
            patch.object(
                audiobooks.supabase,
                "admin_get",
                new=AsyncMock(side_effect=[[_story_row()], []]),
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                await audiobooks.get_story_audiobook("crossing-ubuntu")
        self.assertEqual(raised.exception.status_code, 404)
        self.assertEqual(raised.exception.detail, "Audiobook not found.")

    async def test_story_detail_attaches_the_published_audiobook_summary(self):
        story = {**_story_row(), "publication_status": "published"}
        with patch.object(
            stories.supabase,
            "admin_get",
            new=AsyncMock(
                side_effect=[[story], [], [], [_book_row()]]
            ),
        ):
            result = await stories.get_story("crossing-ubuntu")

        self.assertEqual(result["story"]["audiobook"]["narrator"], "Vera")
        self.assertEqual(result["story"]["audiobook"]["total_duration_seconds"], 25455)

    async def test_story_detail_reports_no_audiobook_when_there_is_none(self):
        story = {**_story_row(), "publication_status": "published"}
        with patch.object(
            stories.supabase,
            "admin_get",
            new=AsyncMock(side_effect=[[story], [], [], []]),
        ):
            result = await stories.get_story("crossing-ubuntu")

        self.assertIsNone(result["story"]["audiobook"])


class ListeningProgressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.user = AuthenticatedUser(
            id="00000000-0000-0000-0000-000000000099",
            email="reader@example.com",
            access_token="test-token",
        )

    async def test_saves_progress_through_the_rpc(self):
        submission = audiobooks.ListeningProgressSubmission(
            progress_percent=42.5,
            last_position={"seconds": 255},
        )
        with (
            patch.object(
                audiobooks.supabase,
                "admin_get",
                new=AsyncMock(
                    side_effect=[
                        [{"id": CHAPTER_ID, "audiobook_id": BOOK_ID}],
                        [{"id": BOOK_ID}],
                    ]
                ),
            ),
            patch.object(
                audiobooks.supabase,
                "user_rpc",
                new=AsyncMock(return_value={"progress_percent": 42.5}),
            ) as user_rpc,
        ):
            result = await audiobooks.save_listening_progress(
                UUID(CHAPTER_ID), submission, self.user
            )

        self.assertEqual(result["progress_percent"], 42.5)
        user_rpc.assert_awaited_once()
        rpc_args = user_rpc.await_args.args
        self.assertEqual(rpc_args[0], "save_listening_progress")
        self.assertEqual(rpc_args[1]["p_audiobook_chapter_id"], CHAPTER_ID)
        self.assertEqual(rpc_args[1]["p_progress_percent"], 42.5)
        self.assertEqual(rpc_args[1]["p_last_position"], {"seconds": 255})
        self.assertEqual(rpc_args[2], "test-token")

    async def test_unknown_chapter_is_a_404(self):
        submission = audiobooks.ListeningProgressSubmission(progress_percent=10)
        with patch.object(
            audiobooks.supabase, "admin_get", new=AsyncMock(return_value=[])
        ):
            with self.assertRaises(HTTPException) as raised:
                await audiobooks.save_listening_progress(
                    UUID(CHAPTER_ID), submission, self.user
                )
        self.assertEqual(raised.exception.status_code, 404)

    async def test_unpublished_audiobook_cannot_save_progress(self):
        submission = audiobooks.ListeningProgressSubmission(progress_percent=10)
        with patch.object(
            audiobooks.supabase,
            "admin_get",
            new=AsyncMock(
                side_effect=[[{"id": CHAPTER_ID, "audiobook_id": BOOK_ID}], []]
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                await audiobooks.save_listening_progress(
                    UUID(CHAPTER_ID), submission, self.user
                )
        self.assertEqual(raised.exception.status_code, 403)

    async def test_progress_percent_is_validated(self):
        with self.assertRaises(ValueError):
            audiobooks.ListeningProgressSubmission(progress_percent=101)


class AudiobookStorageTests(unittest.TestCase):
    def test_audio_url_uses_the_orbit_bucket_not_the_images_bucket(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL):
            url = public_audiobook_url("crossing-ubuntu/01_Chapter.mp3")
        assert url is not None
        self.assertTrue(url.startswith(ORBIT_URL))
        self.assertIn("/audiobook-audio/crossing-ubuntu/01_Chapter.mp3", url)
        self.assertNotIn("story-assets", url)

    def test_audio_url_is_none_when_orbit_is_not_configured(self):
        with patch.object(settings, "orbit_supabase_url", ""):
            self.assertIsNone(public_audiobook_url("crossing-ubuntu/01_Chapter.mp3"))

    def test_missing_path_is_none(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL):
            self.assertIsNone(public_audiobook_url(None))

    def test_offline_url_lives_in_the_offline_folder_next_to_the_streaming_file(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL):
            url = public_audiobook_offline_url("crossing-ubuntu/01_Chapter.mp3")
        assert url is not None
        self.assertTrue(url.startswith(ORBIT_URL))
        self.assertIn("/audiobook-audio/crossing-ubuntu/offline/01_Chapter.mp3", url)

    def test_offline_url_is_none_when_orbit_is_not_configured(self):
        with patch.object(settings, "orbit_supabase_url", ""):
            self.assertIsNone(public_audiobook_offline_url("crossing-ubuntu/01_Chapter.mp3"))
            self.assertIsNone(public_audiobook_download_part_url("crossing-ubuntu", 1))

    def test_offline_url_is_none_for_a_missing_path(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL):
            self.assertIsNone(public_audiobook_offline_url(None))

    def test_download_part_url_points_at_the_part_zip(self):
        with patch.object(settings, "orbit_supabase_url", ORBIT_URL):
            url = public_audiobook_download_part_url("crossing-ubuntu", 2)
        assert url is not None
        self.assertTrue(url.startswith(ORBIT_URL))
        self.assertIn(
            "/audiobook-audio/crossing-ubuntu/offline/crossing-ubuntu-offline-part-2.zip", url
        )


if __name__ == "__main__":
    unittest.main()
