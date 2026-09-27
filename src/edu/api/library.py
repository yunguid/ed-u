"""Library routes: the graph snapshot, node CRUD, links and galaxy positions (shapes in edu.store)."""

from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, FiniteFloat

from edu import store
from edu.api import Conn, Text, User

router = APIRouter()


class NodeIn(BaseModel):
    title: Text
    parent_id: int | None = None
    summary: str = ""
    difficulty: int = Field(2, ge=1, le=4)


class NodePatch(BaseModel):
    """Only the fields present in the request change; "parent_id": null moves the node to the top level."""

    parent_id: int | None = None
    ord: int = 0
    title: Text = ""
    summary: str = ""
    learner_context: str = ""
    expandable: bool = True


class LinkIn(BaseModel):
    src_id: int
    dst_id: int
    kind: Literal["builds_on", "related"]
    why: str = ""


class Position(BaseModel):
    id: int
    x: FiniteFloat
    y: FiniteFloat
    hue: int | None = Field(None, ge=0, le=11)


class LayoutIn(BaseModel):
    positions: list[Position]


@router.get("/api/graph")
async def read_graph(conn: Conn, user: User) -> JSONResponse:
    return JSONResponse(store.snapshot(conn, user))


@router.get("/api/nodes/{node_id}")
async def read_node(node_id: int, conn: Conn, user: User) -> dict[str, Any]:
    return store.node_detail(conn, user, node_id)


@router.post("/api/nodes")
async def create_node(body: NodeIn, conn: Conn, user: User) -> dict[str, Any]:
    node_id = store.create_node(conn, user, body.title, body.parent_id, body.summary, body.difficulty)
    return store.node_view(conn, user, node_id)


@router.patch("/api/nodes/{node_id}")
async def patch_node(node_id: int, body: NodePatch, conn: Conn, user: User) -> dict[str, Any]:
    store.patch_node(conn, user, node_id, body.model_dump(exclude_unset=True))
    return store.node_view(conn, user, node_id)


@router.delete("/api/nodes/{node_id}")
async def delete_node(node_id: int, conn: Conn, user: User) -> dict[str, int]:
    return store.delete_subtree(conn, user, node_id)


@router.post("/api/links")
async def create_link(body: LinkIn, conn: Conn, user: User) -> dict[str, Any]:
    return store.add_link(conn, user, body.src_id, body.dst_id, body.kind, body.why)


@router.delete("/api/links/{link_id}")
async def delete_link(link_id: int, conn: Conn, user: User) -> dict[str, bool]:
    store.delete_link(conn, user, link_id)
    return {"ok": True}


@router.post("/api/layout")
async def place_positions(body: LayoutIn, conn: Conn, user: User) -> dict[str, list[dict[str, Any]]]:
    return {"positions": store.place_positions(conn, user, [p.model_dump() for p in body.positions])}
