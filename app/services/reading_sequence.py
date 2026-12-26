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
