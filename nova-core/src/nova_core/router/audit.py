"""Audit log router — exposes the immutable action log and undo endpoint.

All actions taken by NOVA are recorded in `AuditLog`. This router lets callers
list recent actions and attempt to reverse reversible ones.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel

logger = logging.getLogger("nova_core.router.audit")

router = APIRouter(prefix="/audit", tags=["audit"])


class UndoResponse(BaseModel):
    """Response from attempting to undo an action."""

    success: bool
    action_id: int
    message: str


def _get_audit_log(request: Request):
    """Return the audit log attached to the application state."""
    audit_log = getattr(request.app.state, "audit_log", None)
    if audit_log is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit log not initialized",
        )
    return audit_log


@router.get("")
async def list_audit(
    request: Request,
    limit: int = Query(default=20, ge=1, le=1000, description="Maximum number of entries to return"),
) -> list[dict[str, Any]]:
    """List recent NOVA actions from the immutable audit log."""
    audit_log = _get_audit_log(request)
    return audit_log.get_recent(limit)


@router.get("/{action_id}")
async def get_action(
    request: Request,
    action_id: int,
) -> dict[str, Any]:
    """Get a single audit log entry by ID."""
    audit_log = _get_audit_log(request)
    action = audit_log.get_by_id(action_id)
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Action {action_id} not found",
        )
    return action


@router.post("/{action_id}/undo", response_model=UndoResponse)
async def undo_action(
    request: Request,
    action_id: int,
) -> UndoResponse:
    """Attempt to undo a reversible action.

    Currently marks the action as reversed and performs best-effort cleanup
    for known action types (e.g. deleting a drafted email file). Actions that
    are not reversible return a clear error.
    """
    audit_log = _get_audit_log(request)
    action = audit_log.get_by_id(action_id)
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Action {action_id} not found",
        )

    if not action.get("reversible"):
        return UndoResponse(
            success=False,
            action_id=action_id,
            message=f"Action {action_id} is not reversible",
        )

    if action.get("reversed"):
        return UndoResponse(
            success=False,
            action_id=action_id,
            message=f"Action {action_id} was already reversed",
        )

    details = action.get("action_details") or {}
    action_type = action.get("action_type", "unknown")
    message = f"Action {action_id} ({action_type}) marked as reversed"

    # Best-effort cleanup for known reversible actions
    try:
        if action_type == "email_draft":
            draft_path = details.get("draft_path") or details.get("path")
            if draft_path:
                path = Path(draft_path)
                if path.exists():
                    path.unlink()
                    message += f"; deleted draft at {draft_path}"
        elif action_type in {"file_write", "file_create"}:
            file_path = details.get("path") or details.get("file_path")
            if file_path:
                path = Path(file_path)
                if path.exists() and not details.get("modified_existing"):
                    path.unlink()
                    message += f"; deleted created file at {file_path}"
    except Exception as exc:
        logger.warning("Cleanup during undo of action %s failed: %s", action_id, exc)
        message += f"; cleanup failed: {exc}"

    audit_log.mark_reversed(action_id)

    return UndoResponse(
        success=True,
        action_id=action_id,
        message=message,
    )
