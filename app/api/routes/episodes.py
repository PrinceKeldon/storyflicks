
import asyncio
import json
from typing import Any, Literal
from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.api.deps import get_current_user, get_optional_user, supabase
from app.core.security import AuthenticatedUser
from app.services.reading_sequence import (
    get_reading_sequence,
    neighbours,
    to_nav_item,
)
from app.services.storage import public_storage_url

router = APIRouter()

IN_FILTER_CHUNK_SIZE = 100


async def admin_get_in(
    table: str,
    column: str,
    values,
    params: dict[str, str],
) -> list[dict[str, Any]]:
    """Fetch every row whose `column` is in `values`.

    PostgREST receives filters in the URL query string, so one IN list holding
    every ID eventually exceeds URL length limits. The list is split into
    chunks, and each chunk is paged so PostgREST's per-request row cap cannot
    silently truncate the result. Pass a stable `order` in `params`.
    """
    unique_values = list(dict.fromkeys(str(value) for value in values))
    rows: list[dict[str, Any]] = []
    for start in range(0, len(unique_values), IN_FILTER_CHUNK_SIZE):
        chunk = unique_values[start:start + IN_FILTER_CHUNK_SIZE]
        rows.extend(
            await supabase.admin_get_all(
                table,
                {**params, column: f"in.({','.join(chunk)})"},
            )
        )
    return rows


class ReactionSubmission(BaseModel):
    reaction_codes: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("reaction_codes")
    @classmethod
    def validate_reaction_codes(cls, value: list[str]) -> list[str]:
        if any(not code or len(code) > 64 for code in value):
            raise ValueError("Reaction codes must contain between 1 and 64 characters.")
        return value


class ReviewSubmission(BaseModel):
    headline: str | None = Field(default=None, max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    visibility: Literal["public", "private"] = "public"


class ReadingProgressSubmission(BaseModel):
    progress_percent: float = Field(ge=0, le=100)
    last_position: dict[str, Any] | None = None

    @field_validator("last_position")
    @classmethod
    def validate_last_position(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None and len(json.dumps(value, separators=(",", ":")).encode("utf-8")) > 8192:
            raise ValueError("Reading position metadata must be 8 KB or smaller.")
        return value


async def get_episode_and_story(episode_id: UUID):
    episodes = await supabase.admin_get(
        "episodes",
        {
            "select": "id,story_id,sequence_number,title,synopsis,content,publication_status,published_at",
            "id": f"eq.{episode_id}",
            "deleted_at": "is.null",
            "limit": "1",
        },
    )

    if not episodes:
        raise HTTPException(status_code=404, detail="Episode not found.")

    episode = episodes[0]

    stories = await supabase.admin_get(
        "stories",
        {
            "select": "id,slug,title,publication_status,first_episode_free,section_label,section_label_plural",
            "id": f"eq.{episode['story_id']}",
            "deleted_at": "is.null",
            "limit": "1",
        },
    )

    if not stories:
        raise HTTPException(status_code=404, detail="Story not found.")

    return episode, stories[0]


def is_open_sample(episode: dict, story: dict) -> bool:
    """The free first episode of a published story, readable without an account."""
    return bool(
        story["publication_status"] == "published"
        and episode["publication_status"] == "published"
        and episode["sequence_number"] == 1
        and story.get("first_episode_free")
    )


async def reader_can_access(user_id: str, episode: dict, story: dict) -> bool:
    if (
        story["publication_status"] != "published"
        or episode["publication_status"] != "published"
    ):
        return False

    if episode["sequence_number"] == 1 and story.get("first_episode_free"):
        return True

    entitlements = await supabase.admin_get(
        "episode_entitlements",
        {
            "select": "id",
            "user_id": f"eq.{user_id}",
            "episode_id": f"eq.{episode['id']}",
            "limit": "1",
        },
    )

    return bool(entitlements)


async def build_sample_payload(episode: dict, story: dict) -> dict:
    asset_rows, sequence = await asyncio.gather(
        supabase.admin_get(
            "episode_assets",
            {
                "select": "id,asset_type,storage_path,alt_text,metadata,position",
                "episode_id": f"eq.{episode['id']}",
                "order": "position.asc",
            },
        ),
        get_reading_sequence(supabase, story["id"]),
    )
    # The open sample is the first episode, so its only possible neighbour
    # before it is front matter (public) — the full sequence covers it.
    previous_episode, next_episode = neighbours(sequence, "episode", episode["id"])
    return {
        "sample": True,
        "story": {
            "id": story["id"],
            "slug": story["slug"],
            "title": story["title"],
            "section_label": story.get("section_label") or "Episode",
            "section_label_plural": story.get("section_label_plural") or "Episodes",
        },
        "episode": {
            "id": episode["id"],
            "sequence_number": episode["sequence_number"],
            "title": episode["title"],
            "synopsis": episode.get("synopsis"),
            "content": episode["content"],
            "assets": [
                {**asset, "public_url": public_storage_url(asset.get("storage_path"))}
                for asset in asset_rows
            ],
        },
        "next_episode": next_episode,
        "previous_episode": previous_episode,
        "reading_progress": None,
    }


async def find_previous_item(sequence, position, user, story):
    """Nearest earlier item the reader may open.

    Any material is public, so it is always offered; an earlier episode is
    offered only when the reader can access it (the existing rule, using
    the canonical reader access check).
    """
    episode_count = sum(1 for item in sequence if item["kind"] == "episode")
    for item in reversed(sequence[:position]):
        if item["kind"] == "material":
            return to_nav_item(item, episode_count)
        if await reader_can_access(user.id, item, story):
            return to_nav_item(item, episode_count)
    return None


@router.get("/episodes/{episode_id}")
async def read_episode(
    episode_id: UUID,
    user: AuthenticatedUser | None = Depends(get_optional_user),
):
    episode, story = await get_episode_and_story(episode_id)

    if user is None:
        # Signed-out readers get the open sample (free first episode) and nothing else.
        if not is_open_sample(episode, story):
            raise HTTPException(status_code=401, detail="Sign in to read this section.")
        return await build_sample_payload(episode, story)

    if not await reader_can_access(user.id, episode, story):
        # Explain the actual contribution prerequisite when the episode is
        # published but the reader has not yet qualified from an earlier one.
        if story["publication_status"] == "published" and episode["publication_status"] == "published":
            previous_episodes = await supabase.admin_get(
                "episodes",
                {
                    "select": "id,title,sequence_number",
                    "story_id": f"eq.{story['id']}",
                    "sequence_number": f"lt.{episode['sequence_number']}",
                    "publication_status": "eq.published",
                    "order": "sequence_number.desc",
                },
            )
            for previous in previous_episodes:
                previous_is_accessible = (
                    previous["sequence_number"] == 1 and story.get("first_episode_free")
                )
                if not previous_is_accessible:
                    previous_entitlements = await supabase.admin_get(
                        "episode_entitlements",
                        {
                            "select": "id",
                            "user_id": f"eq.{user.id}",
                            "episode_id": f"eq.{previous['id']}",
                            "limit": "1",
                        },
                    )
                    previous_is_accessible = bool(previous_entitlements)

                if not previous_is_accessible:
                    continue

                participation = await supabase.admin_get(
                    "episode_participations",
                    {
                        "select": "id",
                        "user_id": f"eq.{user.id}",
                        "episode_id": f"eq.{previous['id']}",
                        "limit": "1",
                    },
                )
                if not participation:
                    raise HTTPException(
                        status_code=403,
                        detail={
                            "code": "contribution_required",
                            "message": "This episode is locked until you complete one contribution on the previous episode.",
                            "required_action": "reaction_or_review",
                            "previous_episode": previous,
                            "section_label": story.get("section_label") or "Episode",
                            "section_label_plural": story.get("section_label_plural") or "Episodes",
                            "locked_episode": {
                                "id": episode["id"],
                                "title": episode["title"],
                                "sequence_number": episode["sequence_number"],
                            },
                        },
                    )
                break

        raise HTTPException(
            status_code=403,
            detail={
                "code": "episode_unavailable",
                "message": "This episode is not currently available to your account. Check the episode guide for its release status.",
            },
        )

    # Progress, artwork and navigation are independent after access is verified.
    # Run these reads concurrently without changing the payload or access rules.
    progress_records, asset_rows, sequence = await asyncio.gather(
        supabase.admin_get(
            "reading_progress",
            {
                "select": (
                    "progress_percent,last_position,"
                    "started_at,completed_at,updated_at"
                ),
                "user_id": f"eq.{user.id}",
                "episode_id": f"eq.{episode_id}",
                "limit": "1",
            },
        ),
        supabase.admin_get(
            "episode_assets",
            {
                "select": "id,asset_type,storage_path,alt_text,metadata,position",
                "episode_id": f"eq.{episode_id}",
                "order": "position.asc",
            },
        ),
        get_reading_sequence(supabase, story["id"]),
    )

    reading_progress = progress_records[0] if progress_records else None
    assets = [
        {
            **asset,
            "public_url": public_storage_url(asset.get("storage_path")),
        }
        for asset in asset_rows
    ]
    position = next(
        (
            index
            for index, item in enumerate(sequence)
            if item["kind"] == "episode" and str(item["id"]) == str(episode_id)
        ),
        None,
    )
    # The next item is offered regardless of access: opening it runs the
    # contribution flow that unlocks it, exactly as before for episodes,
    # while a following material needs no unlock at all.
    _, next_episode = neighbours(sequence, "episode", episode_id)
    previous_episode = None
    if position is not None:
        previous_episode = await find_previous_item(sequence, position, user, story)

    return {
        "story": {
            "id": story["id"],
            "slug": story["slug"],
            "title": story["title"],
            "section_label": story.get("section_label") or "Episode",
            "section_label_plural": story.get("section_label_plural") or "Episodes",
        },
        "episode": {
            "id": episode["id"],
            "sequence_number": episode["sequence_number"],
            "title": episode["title"],
            "synopsis": episode.get("synopsis"),
            "content": episode["content"],
            "assets": assets,
        },
        "next_episode": next_episode,
        "previous_episode": previous_episode,
        "reading_progress": reading_progress,
    }


@router.put("/episodes/{episode_id}/progress")
async def save_reading_progress(
    episode_id: UUID,
    submission: ReadingProgressSubmission,
    user: AuthenticatedUser = Depends(get_current_user),
):
    episode, story = await get_episode_and_story(episode_id)

    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(
            status_code=403,
            detail="You cannot save progress for an episode you cannot access.",
        )

    return await supabase.user_rpc(
        "save_reading_progress",
        {
            "p_episode_id": str(episode_id),
            "p_progress_percent": submission.progress_percent,
            "p_last_position": submission.last_position,
        },
        user.access_token,
    )


async def augment_unlock_with_material_next(result, episode, story):
    """Offer the next numbered material as a contribution unlock's next item.

    The contribution RPC only knows episodes: when it finds no next
    episode it returns next_episode null. If the reading sequence
    continues with a back-matter item that carries a chapter number
    (e.g. the Epilogue as chapter 26), the contribution just made is
    exactly what unlocks it — one contribution on this episode — so name
    it as the unlock, with the same fields a granted episode carries.
    There is no entitlement row to grant (the RPC cannot record one for
    a material); the unlock is real because the participation the RPC
    just recorded is the source of truth the Epilogue's access check
    reads. Unnumbered materials (author notes) are public and are not
    chapter unlocks, so they are left alone.
    """
    if not isinstance(result, dict):
        return result
    unlock = result.get("unlock")
    if not isinstance(unlock, dict) or unlock.get("next_episode") is not None:
        return result
    sequence = await get_reading_sequence(supabase, story["id"])
    _, next_item = neighbours(sequence, "episode", episode["id"])
    if (
        next_item is not None
        and next_item["kind"] == "material"
        and next_item.get("sequence_number") is not None
    ):
        unlock["next_episode"] = {
            **next_item,
            "publication_status": "published",
            "access_status": "unlocked",
            "unlocked": True,
            "grant_reason": "reader_contribution",
        }
    return result


@router.post("/episodes/{episode_id}/reactions")
async def submit_reactions(
    episode_id: UUID,
    submission: ReactionSubmission,
    user: AuthenticatedUser = Depends(get_current_user),
):
    episode, story = await get_episode_and_story(episode_id)

    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(
            status_code=403,
            detail="You cannot contribute to an episode you cannot access.",
        )

    result = await supabase.user_rpc(
        "submit_episode_reactions",
        {
            "p_episode_id": str(episode_id),
            "p_reaction_codes": submission.reaction_codes,
        },
        user.access_token,
    )
    return await augment_unlock_with_material_next(result, episode, story)


@router.post("/episodes/{episode_id}/reviews")
async def submit_review(
    episode_id: UUID,
    submission: ReviewSubmission,
    user: AuthenticatedUser = Depends(get_current_user),
):
    episode, story = await get_episode_and_story(episode_id)

    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(
            status_code=403,
            detail="You cannot review an episode you cannot access.",
        )

    if not submission.body.strip():
        raise HTTPException(
            status_code=422,
            detail="Review text cannot be empty.",
        )

    result = await supabase.user_rpc(
        "submit_episode_review",
        {
            "p_episode_id": str(episode_id),
            "p_headline": submission.headline,
            "p_body": submission.body,
            "p_visibility": submission.visibility,
        },
        user.access_token,
    )
    return await augment_unlock_with_material_next(result, episode, story)



@router.post("/reviews/{review_id}/helpful")
async def vote_review_helpful(
    review_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
):
    review_rows = await supabase.admin_get(
        "reviews",
        {"select": "id,episode_id,status,visibility", "id": f"eq.{review_id}", "limit": "1"},
    )
    if not review_rows or review_rows[0]["status"] != "submitted" or review_rows[0]["visibility"] != "public":
        raise HTTPException(status_code=404, detail="Public review not found.")
    episode, story = await get_episode_and_story(review_rows[0]["episode_id"])
    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(status_code=403, detail="You cannot vote on a discussion for an episode you cannot access.")
    return await supabase.user_rpc(
        "vote_review_helpful",
        {"p_review_id": str(review_id)},
        user.access_token,
    )


@router.delete("/reviews/{review_id}/helpful")
async def remove_review_helpful_vote(
    review_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
):
    review_rows = await supabase.admin_get(
        "reviews",
        {"select": "id,episode_id,status,visibility", "id": f"eq.{review_id}", "limit": "1"},
    )
    if not review_rows or review_rows[0]["status"] != "submitted" or review_rows[0]["visibility"] != "public":
        raise HTTPException(status_code=404, detail="Public review not found.")
    episode, story = await get_episode_and_story(review_rows[0]["episode_id"])
    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(status_code=403, detail="You cannot change a vote on a discussion for an episode you cannot access.")
    return await supabase.user_rpc(
        "remove_review_helpful_vote",
        {"p_review_id": str(review_id)},
        user.access_token,
    )


@router.get("/episodes/{episode_id}/review-room")
async def get_review_room(
    episode_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
):
    episode, story = await get_episode_and_story(episode_id)

    if not await reader_can_access(user.id, episode, story):
        raise HTTPException(
            status_code=403,
            detail="You cannot view the Review Room for an episode you cannot access.",
        )

    reviews = await supabase.admin_get_all(
        "reviews",
        {
            "select": "id,user_id,episode_id,headline,body,submitted_at,created_at",
            "episode_id": f"eq.{episode_id}",
            "status": "eq.submitted",
            "visibility": "eq.public",
            "order": "submitted_at.desc,id.desc",
        },
    )

    definitions = await supabase.admin_get(
        "reaction_definitions",
        {
            "select": "id,code,statement,emoji,category,sort_order",
            "is_active": "eq.true",
            "order": "sort_order.asc",
        },
    )

    reader_reactions = await supabase.admin_get_all(
        "reader_reactions",
        {
            "select": "user_id,reaction_id",
            "episode_id": f"eq.{episode_id}",
            "order": "user_id.asc,reaction_id.asc",
        },
    )

    reaction_counts = defaultdict(int)
    my_reactions = set()
    reactions_by_user = defaultdict(list)
    definitions_by_id = {
        definition["id"]: definition for definition in definitions
    }

    for reaction in reader_reactions:
        reaction_id = reaction["reaction_id"]
        reaction_counts[reaction_id] += 1
        reactions_by_user[reaction["user_id"]].append(reaction_id)
        if reaction["user_id"] == user.id:
            my_reactions.add(reaction_id)

    reaction_summary = [
        {
            **definition,
            "count": reaction_counts[definition["id"]],
            "selected_by_me": definition["id"] in my_reactions,
        }
        for definition in definitions
    ]

    review_ids = [review["id"] for review in reviews]

    helpful_counts = defaultdict(int)
    my_helpful_votes = set()
    author_replies = []
    profiles = []
    author_notes = await supabase.admin_get(
        "author_notes",
        {
            "select": "id,episode_id,creator_id,title,body,is_pinned,published_at",
            "story_id": f"eq.{story['id']}",
            "status": "eq.published",
            "order": "is_pinned.desc,published_at.desc",
        },
    )
    author_notes = [
        note for note in author_notes
        if note.get("episode_id") is None or note.get("episode_id") == str(episode_id)
    ]

    if review_ids:
        votes = await admin_get_in(
            "review_helpful_votes",
            "review_id",
            review_ids,
            {
                "select": "user_id,review_id",
                "order": "review_id.asc,user_id.asc",
            },
        )

        for vote in votes:
            helpful_counts[vote["review_id"]] += 1
            if vote["user_id"] == user.id:
                my_helpful_votes.add(vote["review_id"])

        author_replies = await admin_get_in(
            "author_replies",
            "review_id",
            review_ids,
            {
                "select": "id,review_id,creator_id,body,created_at",
                "status": "eq.published",
                "order": "created_at.asc,id.asc",
            },
        )

        profile_ids = {
            review["user_id"] for review in reviews
        } | {
            reply["creator_id"] for reply in author_replies
        } | {
            note["creator_id"] for note in author_notes
        }
    else:
        profile_ids = {
            note["creator_id"] for note in author_notes
        }

    if profile_ids:
        profiles = await admin_get_in(
            "profiles",
            "id",
            profile_ids,
            {
                "select": "id,username,display_name,avatar_path",
                "order": "id.asc",
            },
        )

    profile_map = {
        profile["id"]: profile
        for profile in profiles
    }

    reply_map = {
        reply["review_id"]: {
            "id": reply["id"],
            "body": reply["body"],
            "created_at": reply["created_at"],
            "creator": profile_map.get(reply["creator_id"]),
        }
        for reply in author_replies
    }

    review_results = []

    for review in reviews:
        review_results.append({
            **review,
            "author": profile_map.get(review["user_id"]),
            "reaction_tags": [
                {
                    "code": definitions_by_id[reaction_id]["code"],
                    "statement": definitions_by_id[reaction_id]["statement"],
                    "emoji": definitions_by_id[reaction_id]["emoji"],
                    "category": definitions_by_id[reaction_id]["category"],
                }
                for reaction_id in reactions_by_user.get(review["user_id"], [])
                if reaction_id in definitions_by_id
            ],
            "helpful_count": helpful_counts[review["id"]],
            "helpful_by_me": review["id"] in my_helpful_votes,
            "author_reply": reply_map.get(review["id"]),
        })

    author_note_results = [
        {
            "id": note["id"],
            "title": note.get("title"),
            "body": note["body"],
            "is_pinned": note["is_pinned"],
            "published_at": note["published_at"],
            "author": profile_map.get(note["creator_id"]),
        }
        for note in author_notes
    ]

    available_episode_rows = await supabase.admin_get(
        "episodes",
        {
            "select": "id,title,sequence_number,publication_status",
            "story_id": f"eq.{story['id']}",
            "publication_status": "eq.published",
            "order": "sequence_number.asc",
        },
    )
    # One entitlement query for the whole list instead of one per episode.
    # The story and each episode are already known to be published here, so
    # this mirrors reader_can_access without its per-episode round trip.
    entitlement_rows = await admin_get_in(
        "episode_entitlements",
        "episode_id",
        [item["id"] for item in available_episode_rows],
        {
            "select": "episode_id",
            "user_id": f"eq.{user.id}",
            "order": "episode_id.asc",
        },
    )
    entitled_episode_ids = {row["episode_id"] for row in entitlement_rows}
    available_episodes = []
    for available_episode in available_episode_rows:
        is_free_opener = bool(
            available_episode["sequence_number"] == 1 and story.get("first_episode_free")
        )
        if is_free_opener or available_episode["id"] in entitled_episode_ids:
            available_episodes.append({
                "id": available_episode["id"],
                "title": available_episode["title"],
                "sequence_number": available_episode["sequence_number"],
            })

    own_reviews = await supabase.admin_get(
        "reviews",
        {
            "select": "id,headline,body,visibility,status,submitted_at,updated_at",
            "episode_id": f"eq.{episode_id}",
            "user_id": f"eq.{user.id}",
            "status": "eq.submitted",
            "order": "updated_at.desc",
            "limit": "1",
        },
    )

    participation_rows = await supabase.admin_get(
        "episode_participations",
        {
            "select": "id,qualifying_contribution,first_contributed_at",
            "episode_id": f"eq.{episode_id}",
            "user_id": f"eq.{user.id}",
            "limit": "1",
        },
    )

    # Next follows the same reading sequence as the reader: front matter,
    # chapters, back matter. A following episode keeps the entitlement
    # check. A following material that carries a chapter number (the
    # Epilogue as chapter 26) follows the chapter rule: it is unlocked by
    # one contribution on this episode, so its state is the participation
    # the room already fetched — not unconditionally unlocked. Any other
    # material stays public.
    sequence = await get_reading_sequence(supabase, story["id"])
    _, next_item = neighbours(sequence, "episode", episode_id)

    next_episode = None
    if next_item is not None:
        if next_item["kind"] == "episode":
            next_entitlements = await supabase.admin_get(
                "episode_entitlements",
                {
                    "select": "id,grant_reason,granted_at",
                    "user_id": f"eq.{user.id}",
                    "episode_id": f"eq.{next_item['id']}",
                    "limit": "1",
                },
            )
            next_episode = {
                **next_item,
                "publication_status": "published",
                "unlocked": bool(next_entitlements),
                "grant_reason": next_entitlements[0]["grant_reason"] if next_entitlements else None,
            }
        elif next_item.get("sequence_number") is not None:
            epilogue_unlocked = bool(participation_rows)
            next_episode = {
                **next_item,
                "publication_status": "published",
                "unlocked": epilogue_unlocked,
                "grant_reason": "reader_contribution" if epilogue_unlocked else None,
            }
        else:
            next_episode = {
                **next_item,
                "publication_status": "published",
                "unlocked": True,
                "grant_reason": None,
            }

    return {
        "story": {
            "id": story["id"],
            "slug": story["slug"],
            "title": story["title"],
            "section_label": story.get("section_label") or "Episode",
            "section_label_plural": story.get("section_label_plural") or "Episodes",
        },
        "episode": {
            "id": episode["id"],
            "title": episode["title"],
            "sequence_number": episode["sequence_number"],
        },
        "has_qualified": bool(participation_rows),
        "qualifying_contribution": participation_rows[0]["qualifying_contribution"] if participation_rows else None,
        "my_review": own_reviews[0] if own_reviews else None,
        "next_episode": next_episode,
        "reaction_summary": reaction_summary,
        "reviews": review_results,
        "review_count": len(review_results),
        "author_notes": author_note_results,
        "available_episodes": available_episodes,
    }
