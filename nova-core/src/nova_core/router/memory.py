"""Memory router — GET/POST memory endpoints."""

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

router = APIRouter()


class ForgetRequest(BaseModel):
    """Request to delete a memory entry."""

    id: int = Field(..., description="Interaction ID to delete")


@router.get("/memory/search")
async def search_memory(
    request: Request,
    q: str = Query(..., description="Query string for semantic search"),
    n: int = Query(default=5, description="Number of results to return"),
):
    """Semantic search across stored memories using vector embeddings."""
    return await request.app.state.vector_memory.search(q, collection="interactions", n=n)


@router.get("/memory/recent")
async def recent_memory(
    request: Request,
    limit: int = Query(default=20, description="Number of recent interactions"),
):
    """Retrieve recent interactions from the world model."""
    return await request.app.state.world_model.recent_interactions(limit)


@router.post("/memory/forget")
async def forget_memory(request: Request, req: ForgetRequest):
    """Delete a specific interaction from memory."""
    deleted = await request.app.state.world_model.delete_interaction(req.id)
    return {"deleted": deleted, "id": req.id}
