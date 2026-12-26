import unittest

from app.services.reading_sequence import get_reading_sequence, neighbours, to_nav_item


def episode(eid, seq):
    return {"id": eid, "title": f"Chapter {seq}", "sequence_number": seq,
            "publication_status": "published"}


def material(mid, title, section_type, placement, position=1):
    return {"id": mid, "title": title, "section_type": section_type, "placement": placement,
            "position": position, "created_at": "2026-01-01T00:00:00Z"}


class FakeClient:
    def __init__(self, episodes, materials):
        self.episodes = episodes
        self.materials = materials

    async def admin_get_all(self, table, params=None, page_size=500):
        if table == "episodes":
            return list(self.episodes)
        if table == "story_material_sections":
            return list(self.materials)
        raise AssertionError(f"unexpected table {table}")


class ReadingSequenceTests(unittest.IsolatedAsyncioTestCase):
    async def sequence(self, episodes=None, materials=None):
        client = FakeClient(episodes or [], materials or [])
        return await get_reading_sequence(client, "s1")

    async def test_order_is_front_matter_episodes_back_matter(self):
        seq = await self.sequence(
            [episode("e2", 2), episode("e1", 1)],
            [material("m-after", "Afterword", "afterword", "back_matter", 2),
             material("m-epi", "Epilogue", "epilogue", "back_matter", 1),
             material("m-fore", "Foreword", "foreword", "front_matter", 1)],
        )
        self.assertEqual(
            [item["id"] for item in seq],
            ["m-fore", "e1", "e2", "m-epi", "m-after"],
        )

    async def test_unplaced_materials_are_left_out(self):
        seq = await self.sequence(
            [episode("e1", 1)],
            [material("m-odd", "Odd", "other", "side_matter", 1)],
        )
        self.assertEqual([item["id"] for item in seq], ["e1"])

    async def test_neighbours_cover_the_whole_flow(self):
        seq = await self.sequence(
            [episode("e1", 1), episode("e2", 2)],
            [material("m-fore", "Foreword", "foreword", "front_matter"),
             material("m-epi", "Epilogue", "epilogue", "back_matter", 1),
             material("m-after", "Afterword", "afterword", "back_matter", 2)],
        )
        prev, nxt = neighbours(seq, "material", "m-fore")
        self.assertIsNone(prev)
        self.assertEqual(nxt["kind"], "episode")
        self.assertEqual(nxt["id"], "e1")

        prev, nxt = neighbours(seq, "episode", "e2")
        self.assertEqual(prev["id"], "e1")
        self.assertEqual(nxt["kind"], "material")
        self.assertEqual(nxt["title"], "Epilogue")
        self.assertEqual(nxt["sequence_number"], 3)

        prev, nxt = neighbours(seq, "material", "m-epi")
        self.assertEqual(prev["id"], "e2")
        self.assertEqual(nxt["title"], "Afterword")
        self.assertIsNone(nxt["sequence_number"])

        prev, nxt = neighbours(seq, "material", "m-after")
        self.assertEqual(prev["title"], "Epilogue")
        self.assertIsNone(nxt)

    async def test_neighbours_unknown_item(self):
        seq = await self.sequence([episode("e1", 1)])
        self.assertEqual(neighbours(seq, "episode", "missing"), (None, None))

    def test_epilogue_number_follows_episode_count(self):
        item = to_nav_item(
            {"kind": "material", "id": "m", "title": "Epilogue",
             "section_type": "epilogue", "placement": "back_matter"},
            25,
        )
        self.assertEqual(item["sequence_number"], 26)
        after = to_nav_item(
            {"kind": "material", "id": "m", "title": "Afterword",
             "section_type": "afterword", "placement": "back_matter"},
            25,
        )
        self.assertIsNone(after["sequence_number"])

    def test_episode_nav_item_keeps_existing_shape(self):
        item = to_nav_item(
            {"kind": "episode", "id": "e1", "title": "Chapter 1", "sequence_number": 1},
            2,
        )
        self.assertEqual(
            item,
            {"kind": "episode", "id": "e1", "title": "Chapter 1", "sequence_number": 1},
        )


if __name__ == "__main__":
    unittest.main()
