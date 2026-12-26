import unittest
from uuid import uuid4

from fastapi import HTTPException

from app.api.routes import episodes, materials
from app.api.routes.episodes import ReactionSubmission, ReviewSubmission
from app.core.security import AuthenticatedUser

STORY = {"id": "s1", "slug": "crossing-ubuntu", "title": "Crossing Ubuntu",
         "publication_status": "published", "completion_status": "completed",
         "first_episode_free": True,
         "section_label": "Chapter", "section_label_plural": "Chapters"}


def episode(eid, seq):
    return {"id": eid, "title": f"Chapter {seq}", "sequence_number": seq,
            "publication_status": "published", "story_id": "s1",
            "synopsis": "S", "content": [{"type": "paragraph", "text": "Hello"}],
            "published_at": None}


def material(mid, title, section_type, placement, position=1):
    return {"id": mid, "title": title, "section_type": section_type, "placement": placement,
            "position": position, "created_at": "2026-01-01T00:00:00Z",
            "content": [{"type": "paragraph", "text": "Body"}]}


class FakeSupabase:
    """Fake client for the Epilogue unlock paths.

    Serves the story/episode/material rows for the reading sequence,
    entitlement rows for the ids in ``entitled``, participation rows for
    the ids in ``participated``, and a preset result for ``user_rpc``.
    Everything else returns empty rows.
    """

    def __init__(self, story, eps, mats, entitled=None, participated=None,
                 rpc_result=None):
        self.story, self.eps, self.mats = story, eps, mats
        self.entitled = set(entitled or [])
        self.participated = set(participated or [])
        self.rpc_result = rpc_result

    async def admin_get(self, table, params=None):
        params = params or {}
        if table == "stories":
            return [dict(self.story)]
        if table == "episodes":
            wanted = params.get("id", "")
            if wanted.startswith("eq."):
                return [dict(e) for e in self.eps if e["id"] == wanted[3:]]
            return [dict(e) for e in self.eps]
        if table == "story_material_sections":
            wanted = params.get("id", "")[3:]
            return [dict(m) for m in self.mats if m["id"] == wanted]
        if table == "episode_entitlements":
            wanted = params.get("episode_id", "")
            if wanted.startswith("eq.") and wanted[3:] in self.entitled:
                return [{"id": "ent1", "grant_reason": "reader_contribution",
                         "granted_at": "2026-01-01T00:00:00Z"}]
            return []
        if table == "episode_participations":
            wanted = params.get("episode_id", "")
            if wanted.startswith("eq.") and wanted[3:] in self.participated:
                return [{"id": "p1", "qualifying_contribution": "review"}]
            return []
        return []

    async def admin_get_all(self, table, params=None, page_size=500):
        params = params or {}
        if table == "episodes":
            return [dict(e) for e in self.eps]
        if table == "story_material_sections":
            return [dict(m) for m in self.mats]
        if table == "episode_entitlements":
            in_filter = params.get("episode_id", "")
            ids = in_filter.removeprefix("in.(").removesuffix(")").split(",")
            return [{"episode_id": eid} for eid in ids if eid in self.entitled]
        return []

    async def user_rpc(self, name, payload, token):
        return self.rpc_result


def cu_fixture():
    # Mirror Crossing Ubuntu: 25 chapters, so the Epilogue is chapter 26.
    eps = [episode(f"e{seq}", seq) for seq in range(1, 26)]
    mats = [
        material("m-fore", "Foreword", "foreword", "front_matter", 1),
        material("m-epi", "Epilogue", "epilogue", "back_matter", 1),
        material("m-after", "Afterword", "afterword", "back_matter", 2),
    ]
    return eps, mats


class EpilogueMaterialAccessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original = materials.supabase
        self.user = AuthenticatedUser(id="u1", email=None, access_token="token")

    def tearDown(self):
        materials.supabase = self.original

    def fake(self, entitled=None, participated=None):
        eps, mats = cu_fixture()
        materials.supabase = FakeSupabase(
            dict(STORY), eps, mats, entitled, participated)
        return eps, mats

    async def test_foreword_stays_public_signed_out(self):
        self.fake()
        payload = await materials.read_material("crossing-ubuntu", "m-fore", user=None)
        self.assertEqual(payload["material"]["title"], "Foreword")

    async def test_afterword_stays_public_signed_out(self):
        self.fake()
        payload = await materials.read_material("crossing-ubuntu", "m-after", user=None)
        self.assertEqual(payload["material"]["title"], "Afterword")

    async def test_epilogue_signed_out_is_401(self):
        self.fake()
        with self.assertRaises(HTTPException) as caught:
            await materials.read_material("crossing-ubuntu", "m-epi", user=None)
        self.assertEqual(caught.exception.status_code, 401)

    async def test_epilogue_locked_without_contribution_on_chapter_25(self):
        # Entitled to Chapter 25 but never contributed on it: locked, and
        # the detail names Chapter 25 as the previous episode.
        self.fake(entitled={"e25"})
        with self.assertRaises(HTTPException) as caught:
            await materials.read_material(
                "crossing-ubuntu", "m-epi", user=self.user)
        self.assertEqual(caught.exception.status_code, 403)
        detail = caught.exception.detail
        self.assertEqual(detail["code"], "contribution_required")
        self.assertEqual(detail["required_action"], "reaction_or_review")
        self.assertEqual(detail["previous_episode"]["sequence_number"], 25)
        self.assertEqual(detail["previous_episode"]["title"], "Chapter 25")
        self.assertEqual(detail["locked_episode"]["sequence_number"], 26)
        self.assertEqual(detail["locked_episode"]["title"], "Epilogue")

    async def test_epilogue_opens_after_contribution_on_chapter_25(self):
        self.fake(entitled={"e25"}, participated={"e25"})
        payload = await materials.read_material(
            "crossing-ubuntu", "m-epi", user=self.user)
        self.assertEqual(payload["material"]["title"], "Epilogue")
        self.assertEqual(payload["previous_item"]["sequence_number"], 25)

    async def test_contribution_on_chapter_24_does_not_unlock_epilogue(self):
        # Contributed on Chapter 24 (which unlocks Chapter 25) but never
        # on Chapter 25 itself: the Epilogue stays locked.
        self.fake(entitled={"e24", "e25"}, participated={"e24"})
        with self.assertRaises(HTTPException) as caught:
            await materials.read_material(
                "crossing-ubuntu", "m-epi", user=self.user)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(
            caught.exception.detail["previous_episode"]["sequence_number"], 25)

    async def test_epilogue_locked_names_chapter_24_when_25_unreachable(self):
        # No entitlement for Chapter 25 at all: the nearest accessible
        # episode is Chapter 24, which has no contribution either.
        self.fake(entitled={"e24"})
        with self.assertRaises(HTTPException) as caught:
            await materials.read_material(
                "crossing-ubuntu", "m-epi", user=self.user)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(
            caught.exception.detail["previous_episode"]["sequence_number"], 24)

    async def test_broken_chain_falls_back_to_generic_403(self):
        # Contributed on Chapter 24 (the nearest accessible episode) but
        # Chapter 25 was never unlocked for this reader: the chapter walk
        # has no further step to name, exactly as for a locked chapter.
        self.fake(entitled={"e24"}, participated={"e24"})
        with self.assertRaises(HTTPException) as caught:
            await materials.read_material(
                "crossing-ubuntu", "m-epi", user=self.user)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.detail["code"], "episode_unavailable")


class EpilogueReviewRoomTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_supabase = episodes.supabase
        self.original_get = episodes.get_episode_and_story
        self.user = AuthenticatedUser(id="u1", email=None, access_token="token")

    def tearDown(self):
        episodes.supabase = self.original_supabase
        episodes.get_episode_and_story = self.original_get

    def fake(self, eps, mats, entitled=None, participated=None):
        fake = FakeSupabase(dict(STORY), eps, mats, entitled, participated)
        episodes.supabase = fake

        async def get_episode_and_story(eid):
            match = [e for e in eps if str(e["id"]) == str(eid)]
            return match[0], dict(STORY)

        episodes.get_episode_and_story = get_episode_and_story
        return fake

    async def test_epilogue_next_reports_locked_without_contribution(self):
        eps, mats = cu_fixture()
        self.fake(eps, mats, entitled={e["id"] for e in eps})
        payload = await episodes.get_review_room(eps[24]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertEqual(nxt["kind"], "material")
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertEqual(nxt["sequence_number"], 26)
        self.assertFalse(nxt["unlocked"])
        self.assertIsNone(nxt["grant_reason"])

    async def test_epilogue_next_reports_unlocked_after_contribution(self):
        eps, mats = cu_fixture()
        self.fake(eps, mats, entitled={e["id"] for e in eps},
                  participated={"e25"})
        payload = await episodes.get_review_room(eps[24]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertTrue(nxt["unlocked"])
        self.assertEqual(nxt["grant_reason"], "reader_contribution")


class EpilogueUnlockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_supabase = episodes.supabase
        self.original_get = episodes.get_episode_and_story
        self.user = AuthenticatedUser(id="u1", email=None, access_token="token")

    def tearDown(self):
        episodes.supabase = self.original_supabase
        episodes.get_episode_and_story = self.original_get

    def fake(self, eps, mats, entitled=None, rpc_result=None):
        fake = FakeSupabase(dict(STORY), eps, mats, entitled,
                            rpc_result=rpc_result)
        episodes.supabase = fake

        async def get_episode_and_story(eid):
            match = [e for e in eps if str(e["id"]) == str(eid)]
            return match[0], dict(STORY)

        episodes.get_episode_and_story = get_episode_and_story
        return fake

    async def test_review_on_chapter_25_unlocks_epilogue(self):
        eps, mats = cu_fixture()
        self.fake(eps, mats, entitled={"e25"}, rpc_result={
            "qualified": True,
            "unlock": {"granted": False, "newly_granted": False,
                       "next_episode": None, "reason": "no_next_episode_available"},
        })
        result = await episodes.submit_review(
            "e25", ReviewSubmission(headline=None, body="Loved it.",
                                    visibility="public"), self.user)
        nxt = result["unlock"]["next_episode"]
        self.assertEqual(nxt["kind"], "material")
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertEqual(nxt["sequence_number"], 26)
        self.assertEqual(nxt["publication_status"], "published")
        self.assertEqual(nxt["access_status"], "unlocked")
        self.assertTrue(nxt["unlocked"])
        self.assertEqual(nxt["grant_reason"], "reader_contribution")

    async def test_reaction_on_chapter_25_unlocks_epilogue(self):
        eps, mats = cu_fixture()
        self.fake(eps, mats, entitled={"e25"}, rpc_result={
            "qualified": True,
            "unlock": {"granted": False, "newly_granted": False,
                       "next_episode": None, "reason": "no_next_episode_available"},
        })
        result = await episodes.submit_reactions(
            "e25", ReactionSubmission(reaction_codes=["loved-it"]), self.user)
        nxt = result["unlock"]["next_episode"]
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertTrue(nxt["unlocked"])
        self.assertEqual(nxt["grant_reason"], "reader_contribution")


if __name__ == "__main__":
    unittest.main()
