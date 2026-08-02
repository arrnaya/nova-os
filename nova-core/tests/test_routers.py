"""Smoke tests for newly mounted nova-core routers."""

from __future__ import annotations

import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import HTTPException

from nova_core.router.audit import router as audit_router
from nova_core.router.upgrade import router as upgrade_router


def _make_request(audit_log=None):
    """Build a minimal ASGI request with the given audit log on app.state."""
    request = MagicMock()
    request.app.state = SimpleNamespace(audit_log=audit_log)
    return request


async def test_audit_list_recent():
    """GET /audit should delegate to AuditLog.get_recent."""
    audit_log = MagicMock()
    audit_log.get_recent.return_value = [
        {
            "id": 1,
            "timestamp": "2026-08-01T12:00:00",
            "intent": "test intent",
            "action_type": "email_draft",
            "action_details": {},
            "reversible": 1,
            "reversed": 0,
        }
    ]

    route = next(r for r in audit_router.routes if r.path == "/audit")
    result = await route.endpoint(_make_request(audit_log), limit=10)
    assert result == audit_log.get_recent.return_value
    audit_log.get_recent.assert_called_once_with(10)


async def test_audit_get_by_id_missing():
    """GET /audit/{id} should 404 when the action is missing."""
    audit_log = MagicMock()
    audit_log.get_by_id.return_value = None

    route = next(r for r in audit_router.routes if r.path == "/audit/{action_id}")
    with pytest.raises(HTTPException) as exc_info:
        await route.endpoint(_make_request(audit_log), action_id=42)
    assert exc_info.value.status_code == 404


async def test_audit_undo_non_reversible():
    """POST /audit/{id}/undo should fail gracefully for non-reversible actions."""
    audit_log = MagicMock()
    audit_log.get_by_id.return_value = {
        "id": 2,
        "reversible": 0,
        "reversed": 0,
        "action_type": "web_search",
        "action_details": {},
    }

    route = next(r for r in audit_router.routes if r.path == "/audit/{action_id}/undo")
    result = await route.endpoint(_make_request(audit_log), action_id=2)
    assert result.success is False
    assert "not reversible" in result.message


async def test_audit_undo_reversible():
    """POST /audit/{id}/undo should mark a reversible action as reversed."""
    audit_log = MagicMock()
    audit_log.get_by_id.return_value = {
        "id": 3,
        "reversible": 1,
        "reversed": 0,
        "action_type": "email_draft",
        "action_details": {"draft_path": "/tmp/nonexistent_draft.txt"},
    }

    route = next(r for r in audit_router.routes if r.path == "/audit/{action_id}/undo")
    result = await route.endpoint(_make_request(audit_log), action_id=3)
    assert result.success is True
    assert result.action_id == 3
    audit_log.mark_reversed.assert_called_once_with(3)


def test_upgrade_router_has_expected_routes():
    """The upgrade router should expose the documented endpoints."""
    paths = {r.path for r in upgrade_router.routes}
    assert "/upgrade/status" in paths
    assert "/upgrade/check" in paths
    assert "/upgrade/apply" in paths
    assert "/upgrade/rollback" in paths
    assert "/upgrade/snapshots" in paths


def test_audit_router_has_expected_routes():
    """The audit router should expose the documented endpoints."""
    paths = {r.path for r in audit_router.routes}
    assert "/audit" in paths
    assert "/audit/{action_id}" in paths
    assert "/audit/{action_id}/undo" in paths
