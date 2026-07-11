"""Intent router — POST /intent handler."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

router = APIRouter()


class IntentRequest(BaseModel):
    """Payload for submitting a natural language intent."""

    text: str = Field(..., description="The user's intent in natural language")
    source: str = Field(default="text", description="Source channel: voice | text | shell")
    context_override: Optional[Dict[str, Any]] = Field(
        default=None, description="Optional context overrides"
    )


@router.post("/intent")
async def handle_intent(request: Request, intent_data: IntentRequest) -> dict:
    """Submit natural language intent and receive planned actions + response.

    This is the primary entry point for all user intents. The request is routed
    through the LangGraph task planner, which may invoke file, browser, app,
    email, code, or search agents depending on the intent classification.
    """
    app = request.app
    text = intent_data.text
    source = intent_data.source

    # Build context package
    context = {
        "screen": getattr(app.state.screen_context, "latest_description", ""),
        "clipboard": getattr(app.state.screen_context, "clipboard_content", ""),
        "active_window": getattr(app.state.screen_context, "active_window", ""),
        "memory": await app.state.world_model.relevant_memories(text),
        "recent_files": await app.state.world_model.recent_files(),
    }
    if intent_data.context_override:
        context.update(intent_data.context_override)

    # Plan and execute
    result = await app.state.planner.execute(text, context)
    result["source"] = source

    # Persist interaction
    interaction_id = await app.state.world_model.record_interaction(text, result)
    result["interaction_id"] = interaction_id

    await app.state.vector_memory.store_interaction(
        text, result.get("response", ""), str(interaction_id)
    )

    # Audit logging
    if app.state.audit_log and result.get("actions"):
        for action in result["actions"]:
            app.state.audit_log.log(
                intent=text,
                action_type=action.get("type", "unknown"),
                details=action,
                reversible=action.get("reversible", False),
                undo_data=action.get("undo_data"),
            )

    return result
