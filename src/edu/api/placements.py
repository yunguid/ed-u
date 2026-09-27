"""Placement routes: POST /api/topics, POST /api/nodes/{id}/expand, /api/placements/* (state machine in
edu.placement). A pick that does not fit the library is 422; a placement in the wrong status is 409."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from edu import placement, store
from edu.api import Conn, Jobs, Text, User

router = APIRouter()


class TopicIn(BaseModel):
    text: Text
    via: Literal["voice", "typed"] = "typed"


class ExpandIn(BaseModel):
    text: str = ""


class ChooseIn(BaseModel):
    pick: Literal["proposed"] | int = Field(union_mode="left_to_right")
    umbrella_child_ids: list[int] | None = None
    learner_context: str | None = None


@router.post("/api/topics")
async def add_topic(body: TopicIn, jobs: Jobs, user: User) -> dict[str, Any]:
    placement_id, job_id = placement.start_topic(jobs, user, body.text)
    return {"placement_id": placement_id, "job_id": job_id}


@router.post("/api/nodes/{node_id}/expand")
async def expand_node(node_id: int, jobs: Jobs, user: User, body: ExpandIn | None = None) -> dict[str, Any]:
    placement_id, job_id = placement.start_expand(jobs, user, node_id, (body.text if body else "").strip())
    return {"placement_id": placement_id, "job_id": job_id}


@router.get("/api/placements")
async def list_placements(conn: Conn, user: User, limit: int = Query(20, ge=1, le=200)) -> list[dict[str, Any]]:
    return store.list_placements(conn, user, limit)


@router.get("/api/placements/{placement_id}")
async def read_placement(placement_id: int, conn: Conn, user: User) -> dict[str, Any]:
    return placement.detail(conn, user, placement_id)


@router.post("/api/placements/{placement_id}/choose")
async def choose(placement_id: int, body: ChooseIn, jobs: Jobs, user: User) -> dict[str, str]:
    try:
        job_id = placement.choose(jobs, user, placement_id, body.pick, body.umbrella_child_ids, body.learner_context)
    except placement.ChoiceError as e:
        raise HTTPException(422, str(e)) from None
    return {"job_id": job_id}


@router.post("/api/placements/{placement_id}/cancel")
async def cancel(placement_id: int, jobs: Jobs, user: User) -> dict[str, bool]:
    placement.cancel(jobs, user, placement_id)
    return {"ok": True}


@router.post("/api/placements/{placement_id}/undo")
async def undo(placement_id: int, jobs: Jobs, user: User) -> dict[str, bool]:
    placement.undo(jobs, user, placement_id)
    return {"ok": True}
