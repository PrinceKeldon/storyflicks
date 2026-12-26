import unittest

from app.api.routes import materials

STORY = {"id": "s1", "slug": "crossing-ubuntu", "title": "Crossing Ubuntu",
         "publication_status": "published", "completion_status": "completed",
         "section_label": "Chapter", "section_label_plural": "Chapters"}


def episode(eid, seq):
    return {"id": eid, "title": f"Chapter {seq}", "sequence_number": seq,
            "publication_status": "published"}


def material(mid, title, section_type, placement, position=1):
    return {"id": mid, "title": title, "section_type": section_type, "placement": placement,
            "position": position, "created_at": "2026-01-01T00:00:00Z",
            "content": [{"type": "paragraph", "text": "Body"}]}


class FakeSupabase:
    def __init__(self, story, eps, mats):
        self.story, self.eps, self.mats = story, eps, mats

    async def admin_get(self, table, params=None):
        params = params or {}
        if table == "stories":
            return [self.story]
        if table == "story_material_sections":
            wanted = params.get("id", "")[3:]
            return [m for m in self.mats if m["id"] == wanted]
        return []

    async def admin_get_all(self, table, params=None, page_size=500):
        if table == "episodes":
            return [dict(e) for e in self.eps]
        if table == "story_material_sections":
            return [dict(m) for m in self.mats]
        raise AssertionError(f"unexpected table {table}")


class MaterialReadingFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original = materials.supabase

    def tearDown(self):
        materials.supabase = self.original

    def fake(self):
        # Mirror Crossing Ubuntu: 25 chapters, so the Epilogue is chapter 26.
        eps = [episode(f"e{seq}", seq) for seq in range(1, 26)]
        mats = [
            material("m-fore", "Foreword", "foreword", "front_matter", 1),
            material("m-epi", "Epilogue", "epilogue", "back_matter", 1),
            material("m-after", "Afterword", "afterword", "back_matter", 2),
        ]
        fake = FakeSupabase(dict(STORY), eps, mats)
        materials.supabase = fake
        return fake

    async def test_epilogue_neighbours_are_chapter_25_and_afterword(self):
        self.fake()
        payload = await materials.read_material("crossing-ubuntu", "m-epi")
        self.assertEqual(payload["previous_item"]["kind"], "episode")
        self.assertEqual(payload["previous_item"]["sequence_number"], 25)
        self.assertEqual(payload["next_item"]["kind"], "material")
        self.assertEqual(payload["next_item"]["title"], "Afterword")
        self.assertIsNone(payload["next_item"]["sequence_number"])

    async def test_afterword_is_last_with_no_next(self):
        self.fake()
        payload = await materials.read_material("crossing-ubuntu", "m-after")
        self.assertEqual(payload["previous_item"]["title"], "Epilogue")
        self.assertEqual(payload["previous_item"]["sequence_number"], 26)
        self.assertIsNone(payload["next_item"])
        self.assertEqual(payload["story"]["completion_status"], "completed")

    async def test_foreword_next_is_chapter_1(self):
        self.fake()
        payload = await materials.read_material("crossing-ubuntu", "m-fore")
        self.assertIsNone(payload["previous_item"])
        self.assertEqual(payload["next_item"]["kind"], "episode")
        self.assertEqual(payload["next_item"]["sequence_number"], 1)


if __name__ == "__main__":
    unittest.main()
