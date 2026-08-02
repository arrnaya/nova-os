"""NOVA Core FastAPI application entry point.

Exposes REST endpoints for intent handling, context retrieval, and health checks,
plus WebSocket endpoints for real-time voice and shell communication.
"""

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .context.screen import ScreenContext
from .intelligence.planner import TaskPlanner
from .intelligence.router import ModelRouter
from .memory.vector_store import VectorMemory
from .memory.world_model import WorldModel
from .os_awareness.state import SystemState
from .security.audit import AuditLog
from .router.audit import router as audit_router
from .router.context import router as context_router
from .router.intent import router as intent_router
from .router.memory import router as memory_router
from .router.os_awareness import router as os_awareness_router
from .router.upgrade import router as upgrade_router

logger = logging.getLogger("nova_core")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — initialize services on startup, cleanup on shutdown."""
    logger.info("Starting NOVA Core v%s...", "0.1.0")

    app.state.planner = TaskPlanner()
    app.state.router = ModelRouter()
    app.state.world_model = WorldModel()
    app.state.vector_memory = VectorMemory()
    app.state.screen_context = ScreenContext()
    app.state.audit_log = AuditLog()
    app.state.os_awareness = SystemState()

    # Start background loops
    asyncio.create_task(app.state.screen_context.run_loop())
    asyncio.create_task(app.state.os_awareness.start())

    yield

    # Shutdown
    logger.info("Shutting down NOVA Core...")
    app.state.screen_context.stop()
    await app.state.os_awareness.stop()
    app.state.world_model.close()
    app.state.audit_log.close()


app = FastAPI(
    title="NOVA Core",
    description="NOVA OS Intelligence Core Service",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Wire routers
app.include_router(intent_router, prefix="", tags=["intent"])
app.include_router(context_router, prefix="", tags=["context"])
app.include_router(memory_router, prefix="", tags=["memory"])
app.include_router(os_awareness_router, prefix="", tags=["os-awareness"])
app.include_router(audit_router, prefix="", tags=["audit"])
app.include_router(upgrade_router, prefix="", tags=["upgrade"])


async def _handle_intent(data: dict) -> dict:
    """Shared intent handler used by WebSocket endpoints."""
    text = data.get("text", "")
    source = data.get("source", "text")

    # Build context package
    context = {
        "screen": getattr(app.state.screen_context, "latest_description", ""),
        "clipboard": getattr(app.state.screen_context, "clipboard_content", ""),
        "active_window": getattr(app.state.screen_context, "active_window", ""),
        "os_state": app.state.os_awareness.latest_snapshot.summary,
        "memory": await app.state.world_model.relevant_memories(text),
        "recent_files": await app.state.world_model.recent_files(),
    }
    if data.get("context_override"):
        context.update(data["context_override"])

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


@app.get("/health")
async def health():
    """Service health check."""
    return {
        "status": "ok",
        "version": "0.1.0",
        "models_loaded": True,
        "services": {
            "ollama": settings.ollama_host,
            "core_port": settings.core_port,
            "upgrade_port": settings.upgrade_port,
        },
        "routers": [
            "intent",
            "context",
            "memory",
            "os-awareness",
            "audit",
            "upgrade",
        ],
    }


@app.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket):
    """WebSocket endpoint for real-time voice communication."""
    await websocket.accept()
    try:
        while True:
            data = json.loads(await websocket.receive_text())
            if data.get("type") == "voice_intent":
                result = await _handle_intent(data)
                await websocket.send_text(
                    json.dumps({
                        "speak": result.get("voice_response"),
                        "actions": result.get("actions", []),
                        "display": result.get("response"),
                    })
                )
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.error("WebSocket error: %s", exc)


@app.websocket("/ws/shell")
async def shell_websocket(websocket: WebSocket):
    """WebSocket endpoint for shell real-time updates."""
    await websocket.accept()
    try:
        while True:
            data = json.loads(await websocket.receive_text())
            if data.get("type") == "shell_intent":
                result = await _handle_intent(data)
                await websocket.send_text(
                    json.dumps({
                        "response": result.get("response"),
                        "actions": result.get("actions", []),
                    })
                )
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.error("Shell WebSocket error: %s", exc)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.core_port)
