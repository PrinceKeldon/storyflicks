import unittest
from uuid import uuid4

from app.api.routes import episodes
from app.api.routes.episodes import ReactionSubmission, ReviewSubmission
from app.core.security import AuthenticatedUser

STORY = {"id": "s1", "slug": "crossing-ubuntu", "title": "Crossing Ubuntu",
         "publication_status": "published", "completion_status": "completed",
         "section_label": "Chapter", "section_label_plural": "Chapters"}


def episode(eid, seq):
    return {"id": eid, "title": f"Chapter {seq}", "sequence_number": seq,
            "publication_status": "published", "story_id": "s1"}


def material(mid, title, section_type, placement, position=1):
    return {"id": mid, "title": title, "section_type": section_type, "placement": placement,
            "position": position, "created_at": "2026-01-01T00:00:00Z"}


class FakeSupabase:
    """Fake client for the review-room and submit paths.

    Returns empty rows for every discussion query; serves the episode and
    material rows for the reading sequence, entitlement rows for the ids
    in ``entitled``, participation rows for the ids in ``participated``,
    and a preset result for ``user_rpc``.
    """

    def __init__(self, eps, mats, entitled=None, rpc_result=None, participated=None):
        self.eps = eps
        self.mats = mats
        self.entitled = set(entitled or [])
        self.participated = set(participated or [])
        self.rpc_result = rpc_result

    async def admin_get(self, table, params=None):
        params = params or {}
        if table == "episodes":
            return [dict(e) for e in self.eps]
        if table == "episode_entitlements":
            wanted = params.get("episode_id", "")
            if wanted.startswith("eq."):
                eid = wanted[3:]
                if eid in self.entitled:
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


class ReviewRoomNextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_supabase = episodes.supabase
        self.original_get = episodes.get_episode_and_story
        self.original_access = episodes.reader_can_access
        self.user = AuthenticatedUser(id="u1", email=None, access_token="tok")

    def tearDown(self):
        episodes.supabase = self.original_supabase
        episodes.get_episode_and_story = self.original_get
        episodes.reader_can_access = self.original_access

    def fake(self, eps, mats, entitled=None, rpc_result=None, participated=None):
        # Mirror Crossing Ubuntu: 25 chapters, so the Epilogue is chapter 26.
        fake = FakeSupabase(eps, mats, entitled, rpc_result, participated)
        episodes.supabase = fake

        async def get_episode_and_story(eid):
            match = [e for e in eps if str(e["id"]) == str(eid)]
            return match[0], dict(STORY)

        async def reader_can_access(user_id, episode, story):
            return True

        episodes.get_episode_and_story = get_episode_and_story
        episodes.reader_can_access = reader_can_access
        return fake

    def cu_fixture(self):
        eps = [episode(str(uuid4()), seq) for seq in range(1, 26)]
        mats = [
            material("m-fore", "Foreword", "foreword", "front_matter", 1),
            material("m-epi", "Epilogue", "epilogue", "back_matter", 1),
            material("m-after", "Afterword", "afterword", "back_matter", 2),
        ]
        return eps, mats

    async def test_next_after_last_chapter_is_the_epilogue(self):
        eps, mats = self.cu_fixture()
        # The Epilogue is a chapter now: locked until the reader has
        # contributed on Chapter 25, unlocked after.
        self.fake(eps, mats, entitled={e["id"] for e in eps})
        payload = await episodes.get_review_room(eps[24]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertEqual(nxt["kind"], "material")
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertEqual(nxt["sequence_number"], 26)
        self.assertFalse(nxt["unlocked"])
        self.assertIsNone(nxt["grant_reason"])
        self.assertEqual(nxt["publication_status"], "published")
        self.assertEqual(len(payload["available_episodes"]), 25)

        self.fake(eps, mats, entitled={e["id"] for e in eps},
                  participated={eps[24]["id"]})
        payload = await episodes.get_review_room(eps[24]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertTrue(nxt["unlocked"])
        self.assertEqual(nxt["grant_reason"], "reader_contribution")

    async def test_next_mid_story_is_an_episode_with_entitlement(self):
        eps, mats = self.cu_fixture()
        self.fake(eps, mats)
        payload = await episodes.get_review_room(eps[11]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertEqual(nxt["kind"], "episode")
        self.assertEqual(nxt["id"], eps[12]["id"])
        self.assertEqual(nxt["sequence_number"], 13)
        self.assertFalse(nxt["unlocked"])
        self.assertIsNone(nxt["grant_reason"])

        self.fake(eps, mats, entitled={eps[12]["id"]})
        payload = await episodes.get_review_room(eps[11]["id"], self.user)
        nxt = payload["next_episode"]
        self.assertTrue(nxt["unlocked"])
        self.assertEqual(nxt["grant_reason"], "reader_contribution")

    async def test_next_is_none_without_back_matter(self):
        eps, _mats = self.cu_fixture()
        self.fake(eps, [])
        payload = await episodes.get_review_room(eps[24]["id"], self.user)
        self.assertIsNone(payload["next_episode"])

    async def test_submit_reaction_offers_epilogue_when_no_next_episode(self):
        eps, mats = self.cu_fixture()
        self.fake(eps, mats, rpc_result={
            "qualified": True,
            "unlock": {"granted": False, "newly_granted": False,
                       "next_episode": None, "reason": "no_next_episode_available"},
        })
        result = await episodes.submit_reactions(
            eps[24]["id"], ReactionSubmission(reaction_codes=["loved-it"]), self.user)
        nxt = result["unlock"]["next_episode"]
        self.assertEqual(nxt["kind"], "material")
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertEqual(nxt["sequence_number"], 26)
        self.assertEqual(nxt["publication_status"], "published")
        self.assertEqual(nxt["access_status"], "unlocked")

    async def test_submit_review_keeps_the_rpc_episode_next(self):
        eps, mats = self.cu_fixture()
        rpc_next = {"id": eps[12]["id"], "title": "Chapter 13",
                    "publication_status": "published", "access_status": "unlocked"}
        self.fake(eps, mats, rpc_result={
            "qualified": True,
            "unlock": {"granted": True, "newly_granted": True,
                       "next_episode": dict(rpc_next)},
        })
        result = await episodes.submit_review(
            eps[11]["id"],
            ReviewSubmission(headline=None, body="Loved it.", visibility="public"),
            self.user)
        self.assertEqual(result["unlock"]["next_episode"], rpc_next)


if __name__ == "__main__":
    unittest.main()
