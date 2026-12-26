"""One ordered reading sequence per story.

Front matter (by position), then published episodes (by sequence number),
then back matter (by position). Reader navigation is derived from that
sequence, so any story with front/back matter gets the same
Foreword -> chapters -> Epilogue -> Afterword flow.

The Supabase client is passed in (rather than imported) so route tests can
substitute their fakes the way they already do for the route modules.
"""
import asyncio
from typing import Any


def to_nav_item(item: dict[str, Any], episode_count: int) -> dict[str, Any]:
    """Public navigation shape for one sequence item.

    Keeps the existing episode fields (id, title, sequence_number) and adds
    ``kind`` so the frontend can link to /read/... vs /material/... .
    Materials carry their section_type/placement; only an epilogue carries
    a chapter number (the next chapter after the last episode), mirroring
    the story page — every other section is unnumbered.
    """
    if item["kind"] == "episode":
        return {
            "kind": "episode",
            "id": item["id"],
            "title": item["title"],
            "sequence_number": item["sequence_number"],
        }
    return {
        "kind": "material",
        "id": item["id"],
        "title": item["title"],
        "sequence_number": episode_count + 1 if item.get("section_type") == "epilogue" else None,
        "section_type": item.get("section_type"),
        "placement": item.get("placement"),
    }


async def get_reading_sequence(client, story_id: str) -> list[dict[str, Any]]:
    """Fetch the story's ordered reading sequence."""
    episodes, materials = await asyncio.gather(
        client.admin_get_all(
            "episodes",
            {
                "select": "id,title,sequence_number,publication_status",
                "story_id": f"eq.{story_id}",
                "publication_status": "eq.published",
                "deleted_at": "is.null",
                "order": "sequence_number.asc",
            },
        ),
        client.admin_get_all(
            "story_material_sections",
            {
                "select": "id,title,section_type,placement,position,created_at",
                "story_id": f"eq.{story_id}",
                "publication_status": "eq.published",
                "is_visible": "eq.true",
                "deleted_at": "is.null",
                "order": "position.asc,created_at.asc",
            },
        ),
    )
    # Sort here, not just in the query, so the sequence holds whatever
    # order the rows arrive in.
    front = sorted(
        (item for item in materials if item.get("placement") == "front_matter"),
        key=lambda item: (item.get("position") or 0, item.get("created_at") or ""),
    )
    back = sorted(
        (item for item in materials if item.get("placement") == "back_matter"),
        key=lambda item: (item.get("position") or 0, item.get("created_at") or ""),
    )
    ordered_episodes = sorted(episodes, key=lambda item: item.get("sequence_number") or 0)
    return (
        [{**item, "kind": "material"} for item in front]
        + [{**item, "kind": "episode"} for item in ordered_episodes]
        + [{**item, "kind": "material"} for item in back]
    )


async def chapter_material_unlock_state(
    client, story: dict[str, Any], user_id: str, material: dict[str, Any],
    sequence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Unlock state for a back-matter item that carries a chapter number.

    A numbered back-matter item (today: the Epilogue, chapter N+1) follows
    the chapter rule exactly, split the way the episode read path splits
    it — access and the lock message are two different lookups:

    - Access (``qualified``): one contribution — a reaction or a review —
      on the immediately preceding episode (the last episode) unlocks it.
      That is the grant the contribution RPC would have recorded had this
      been an episode. The contribution RPC only knows episodes, so no
      entitlement row can exist for a material; the state is derived from
      the reader's episode_participations on that episode, the same source
      of truth the grant uses. A contribution on an earlier episode does
      not qualify: it unlocks the episode after it, not this chapter.
    - Lock message (``previous_episode``): the nearest earlier episode
      the reader can access (free first episode, or an
      episode_entitlements row) that they have not contributed on — the
      chapter walk, exactly. None when the reader already contributed on
      the nearest accessible episode (or can access none), in which case
      the caller falls back to the generic unavailable error, as the
      chapter read path does.

    Returns {"qualified": bool, "previous_episode": dict | None,
    "episode_count": int}. Unnumbered materials are public and always
    qualify.
    """
    if sequence is None:
        sequence = await get_reading_sequence(client, story["id"])
    episode_count = sum(1 for item in sequence if item["kind"] == "episode")
    if material.get("section_type") != "epilogue":
        return {
            "qualified": True,
            "previous_episode": None,
            "episode_count": episode_count,
        }
    episodes_desc = sorted(
        (item for item in sequence if item["kind"] == "episode"),
        key=lambda item: item.get("sequence_number") or 0,
        reverse=True,
    )
    entitled_ids: set[str] = set()
    episode_ids = [str(item["id"]) for item in episodes_desc]
    for start in range(0, len(episode_ids), 100):
        chunk = episode_ids[start:start + 100]
        rows = await client.admin_get_all(
            "episode_entitlements",
            {
                "select": "episode_id",
                "user_id": f"eq.{user_id}",
                "episode_id": f"in.({','.join(chunk)})",
            },
        )
        entitled_ids.update(str(row["episode_id"]) for row in rows)

    def is_accessible(item: dict[str, Any]) -> bool:
        return (
            item.get("sequence_number") == 1 and story.get("first_episode_free")
        ) or str(item["id"]) in entitled_ids

    async def has_participation(item: dict[str, Any]) -> bool:
        rows = await client.admin_get(
            "episode_participations",
            {
                "select": "id",
                "user_id": f"eq.{user_id}",
                "episode_id": f"eq.{item['id']}",
                "limit": "1",
            },
        )
        return bool(rows)

    immediate = episodes_desc[0] if episodes_desc else None
    immediate_has_participation = (
        await has_participation(immediate) if immediate is not None else None
    )
    qualified = bool(immediate_has_participation)
    previous_for_message = None
    if not qualified:
        for item in episodes_desc:
            if not is_accessible(item):
                continue
            if immediate is not None and str(item["id"]) == str(immediate["id"]):
                has_part = immediate_has_participation
            else:
                has_part = await has_participation(item)
            if not has_part:
                previous_for_message = item
            break
    return {
        "qualified": qualified,
        "previous_episode": previous_for_message,
        "episode_count": episode_count,
    }


def neighbours(
    sequence: list[dict[str, Any]], kind: str, item_id
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(previous, next) nav items around the item, or None at either end."""
    episode_count = sum(1 for item in sequence if item["kind"] == "episode")
    position = next(
        (
            index
            for index, item in enumerate(sequence)
            if item["kind"] == kind and str(item["id"]) == str(item_id)
        ),
        None,
    )
    if position is None:
        return None, None
    previous = to_nav_item(sequence[position - 1], episode_count) if position > 0 else None
    next_item = (
        to_nav_item(sequence[position + 1], episode_count)
        if position + 1 < len(sequence)
        else None
    )
    return previous, next_item
