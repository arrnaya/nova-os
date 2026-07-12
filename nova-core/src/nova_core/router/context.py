"""Context router — GET /context handler."""

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/context")
async def get_context(request: Request) -> dict:
    """Get current OS context snapshot.

    Returns the latest screen description, clipboard content, active window
    title, recently accessed files, and OS awareness summary. This endpoint
    is polled by the shell and other services to maintain ambient awareness.
    """
    app = request.app
    os_summary = ""
    if hasattr(app.state, "os_awareness"):
        os_summary = app.state.os_awareness.latest_snapshot.summary

    return {
        "screen": getattr(app.state.screen_context, "latest_description", ""),
        "clipboard": getattr(app.state.screen_context, "clipboard_content", ""),
        "active_window": getattr(app.state.screen_context, "active_window", ""),
        "os_state": os_summary,
        "recent_files": await app.state.world_model.recent_files(limit=10),
    }
