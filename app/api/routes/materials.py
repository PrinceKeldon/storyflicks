from typing import Any, Literal
from datetime import datetime, timezone
from uuid import UUID
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from app.api.deps import get_current_user, get_optional_user, supabase
from app.core.security import AuthenticatedUser
from app.services.reading_sequence import (
    chapter_material_unlock_state,
    get_reading_sequence,
    neighbours,
)

router=APIRouter()
SectionType=Literal["dedication","foreword","preface","author_note","prologue","epilogue","afterword","acknowledgements","about_author","further_reading","other"]
Placement=Literal["front_matter","back_matter"]

class MaterialSubmission(BaseModel):
 title:str=Field(min_length=1,max_length=200)
 section_type:SectionType="other"
 placement:Placement
 position:int=Field(default=0,ge=0,le=10000)
 content:Any=Field(default_factory=list)
 publication_status:Literal["draft","published"]="draft"
 is_visible:bool=True
 @field_validator("title")
 @classmethod
 def nonblank(cls,v):
  if not v.strip(): raise ValueError("A section title is required.")
  return v.strip()
 @field_validator("content")
 @classmethod
 def bounded_content(cls,v):
  try: size=len(json.dumps(v,ensure_ascii=False,separators=(",",":")).encode())
  except (TypeError,ValueError): raise ValueError("Content must be valid JSON.")
  if size>2*1024*1024: raise ValueError("A section cannot exceed 2 MB.")
  if not isinstance(v,(list,dict)): raise ValueError("Content must be a list of manuscript blocks.")
  return v

async def editor_access(story_id:UUID,user:AuthenticatedUser):
 p=await supabase.admin_get("creator_profiles",{"id":f"eq.{user.id}","status":"eq.active","limit":"1"})
 a=await supabase.admin_get("story_creators",{"story_id":f"eq.{story_id}","creator_id":f"eq.{user.id}","role":"in.(owner,author,editor)","limit":"1"})
 if not p or not a: raise HTTPException(403,"You do not have permission to manage this story.")

@router.get("/creator/stories/{story_id}/materials")
async def list_materials(story_id:UUID,user:AuthenticatedUser=Depends(get_current_user)):
 await editor_access(story_id,user)
 rows=await supabase.admin_get("story_material_sections",{"select":"id,story_id,title,section_type,placement,position,content,publication_status,is_visible,created_at,updated_at","story_id":f"eq.{story_id}","deleted_at":"is.null","order":"placement.asc,position.asc,created_at.asc","limit":"200"})
 return {"materials":rows}

@router.post("/creator/stories/{story_id}/materials")
async def create_material(story_id:UUID,body:MaterialSubmission,user:AuthenticatedUser=Depends(get_current_user)):
 await editor_access(story_id,user)
 await supabase.admin_insert("story_material_sections",{"story_id":str(story_id),"title":body.title,"section_type":body.section_type,"placement":body.placement,"position":body.position,"content":body.content,"publication_status":body.publication_status,"is_visible":body.is_visible,"created_by":str(user.id)})
 rows=await supabase.admin_get("story_material_sections",{"select":"id,story_id,title,section_type,placement,position,content,publication_status,is_visible,created_at,updated_at","story_id":f"eq.{story_id}","order":"created_at.desc","limit":"1"})
 if not rows: raise HTTPException(500,"Section saved but could not be reloaded.")
 return rows[0]

@router.put("/creator/stories/{story_id}/materials/{material_id}")
async def update_material(story_id:UUID,material_id:UUID,body:MaterialSubmission,user:AuthenticatedUser=Depends(get_current_user)):
 await editor_access(story_id,user)
 found=await supabase.admin_get("story_material_sections",{"select":"id","id":f"eq.{material_id}","story_id":f"eq.{story_id}","deleted_at":"is.null","limit":"1"})
 if not found: raise HTTPException(404,"Story material section not found.")
 await supabase.admin_patch("story_material_sections",{"id":f"eq.{material_id}","story_id":f"eq.{story_id}","deleted_at":"is.null"},{"title":body.title,"section_type":body.section_type,"placement":body.placement,"position":body.position,"content":body.content,"publication_status":body.publication_status,"is_visible":body.is_visible,"updated_at":datetime.now(timezone.utc).isoformat()})
 rows=await supabase.admin_get("story_material_sections",{"select":"id,story_id,title,section_type,placement,position,content,publication_status,is_visible,created_at,updated_at","id":f"eq.{material_id}","limit":"1"})
 return rows[0] if rows else {"id":str(material_id)}

@router.post("/creator/stories/{story_id}/materials/{material_id}/hide")
async def hide_material(story_id:UUID,material_id:UUID,user:AuthenticatedUser=Depends(get_current_user)):
 await editor_access(story_id,user)
 found=await supabase.admin_get("story_material_sections",{"select":"id","id":f"eq.{material_id}","story_id":f"eq.{story_id}","deleted_at":"is.null","limit":"1"})
 if not found: raise HTTPException(404,"Story material section not found.")
 await supabase.admin_patch("story_material_sections",{"id":f"eq.{material_id}","story_id":f"eq.{story_id}"},{"is_visible":False,"publication_status":"draft"})
 return {"id":str(material_id),"hidden":True}

@router.post("/creator/stories/{story_id}/materials/{material_id}/restore")
async def restore_material(story_id:UUID,material_id:UUID,user:AuthenticatedUser=Depends(get_current_user)):
 await editor_access(story_id,user)
 found=await supabase.admin_get("story_material_sections",{"select":"id","id":f"eq.{material_id}","story_id":f"eq.{story_id}","limit":"1"})
 if not found: raise HTTPException(404,"Story material section not found.")
 await supabase.admin_patch("story_material_sections",{"id":f"eq.{material_id}","story_id":f"eq.{story_id}"},{"is_visible":True,"publication_status":"draft","updated_at":datetime.now(timezone.utc).isoformat()})
 return {"id":str(material_id),"restored":True,"publication_status":"draft","is_visible":True}

@router.get("/stories/{slug}/materials/{material_id}")
async def read_material(slug:str,material_id:UUID,user:AuthenticatedUser|None=Depends(get_optional_user)):
 stories=await supabase.admin_get("stories",{"select":"id,slug,title,publication_status,completion_status,section_label,section_label_plural,first_episode_free","slug":f"eq.{slug}","publication_status":"eq.published","limit":"1"})
 if not stories: raise HTTPException(404,"Story not found.")
 rows=await supabase.admin_get("story_material_sections",{"select":"id,title,section_type,placement,content","id":f"eq.{material_id}","story_id":f"eq.{stories[0]['id']}","publication_status":"eq.published","is_visible":"eq.true","deleted_at":"is.null","limit":"1"})
 if not rows: raise HTTPException(404,"Story material not found.")
 sequence=await get_reading_sequence(supabase,stories[0]["id"])
 # Most materials are public and need no access check. A back-matter item
 # that carries a chapter number (the Epilogue, chapter N+1) follows the
 # chapter rule exactly: one contribution (a reaction or a review) on the
 # previous episode unlocks it — same 401/403 treatment as a locked
 # chapter, naming the previous episode in the contribution detail.
 if rows[0].get("section_type")=="epilogue":
  if user is None:
   raise HTTPException(status_code=401,detail="Sign in to read this section.")
  state=await chapter_material_unlock_state(supabase,stories[0],user.id,rows[0],sequence)
  if not state["qualified"]:
   previous=state["previous_episode"]
   if previous is not None:
    raise HTTPException(
     status_code=403,
     detail={
      "code":"contribution_required",
      "message":"This episode is locked until you complete one contribution on the previous episode.",
      "required_action":"reaction_or_review",
      "previous_episode":{"id":previous["id"],"title":previous["title"],"sequence_number":previous["sequence_number"]},
      "section_label":stories[0].get("section_label") or "Episode",
      "section_label_plural":stories[0].get("section_label_plural") or "Episodes",
      "locked_episode":{"id":rows[0]["id"],"title":rows[0]["title"],"sequence_number":state["episode_count"]+1},
     },
    )
   raise HTTPException(
    status_code=403,
    detail={
     "code":"episode_unavailable",
     "message":"This episode is not currently available to your account. Check the episode guide for its release status.",
    },
   )
 previous_item,next_item=neighbours(sequence,"material",material_id)
 return {"story":stories[0],"material":rows[0],"next_item":next_item,"previous_item":previous_item}
