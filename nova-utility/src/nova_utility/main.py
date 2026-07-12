"""FastAPI service entrypoint for the NOVA Utility Generator.

Exposes REST endpoints for:
- Generating utilities from natural language intent
- Validating existing scripts
- Running sandboxed tests
- Querying audit logs
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from nova_utility.audit import UtilityAuditLog
from nova_utility.config import settings
from nova_utility.generator import GenerationResult, GenerationStatus, UtilityGenerator
from nova_utility.sandbox import SandboxExecutor
from nova_utility.templates import UtilityType
from nova_utility.validator import SecurityValidator

logger = logging.getLogger("nova_utility.main")


# ---------------------------------------------------------------------------
# Pydantic request/response models
# ---------------------------------------------------------------------------

class ConvenienceGenerateRequest(BaseModel):
    """Request for convenience generation endpoints (type is implied by endpoint)."""

    params: dict[str, Any] = Field(default_factory=dict, description="Template parameters")
    source_intent: str | None = Field(None, description="Original user intent")
    user_id: str | None = Field(None, description="User ID for audit")
    install: bool = Field(default=False, description="Install after generation")
    run_tests: bool = Field(default=True, description="Run sandbox tests")


class GenerateRequest(BaseModel):
    """Request to generate a new utility."""

    utility_type: str = Field(..., description="Type of utility to generate")
    params: dict[str, Any] = Field(default_factory=dict, description="Template parameters")
    source_intent: str | None = Field(None, description="Original user intent")
    user_id: str | None = Field(None, description="User ID for audit")
    install: bool = Field(default=False, description="Install after generation")
    run_tests: bool = Field(default=True, description="Run sandbox tests")


class GenerateResponse(BaseModel):
    """Response from utility generation."""

    success: bool
    status: str
    utility_name: str
    utility_type: str
    content_hash: str | None = None
    install_path: str | None = None
    validation_passed: bool | None = None
    sandbox_passed: bool | None = None
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    audit_event_id: int | None = None


class ValidateRequest(BaseModel):
    """Request to validate existing utility content."""

    content: str = Field(..., description="Utility content to validate")
    utility_type: str = Field(..., description="Type of utility")


class ValidateResponse(BaseModel):
    """Response from validation."""

    passed: bool
    utility_type: str
    content_hash: str
    critical_count: int
    error_count: int
    warning_count: int
    violations: list[dict[str, Any]] = Field(default_factory=list)
    capabilities: dict[str, str] = Field(default_factory=dict)


class SandboxTestRequest(BaseModel):
    """Request to run a sandbox test."""

    content: str = Field(..., description="Script content to test")
    utility_type: str = Field(..., description="Type of script")
    args: list[str] = Field(default_factory=list, description="Arguments")


class SandboxTestResponse(BaseModel):
    """Response from sandbox test."""

    passed: bool
    stdout: str = ""
    stderr: str = ""
    return_code: int | None = None
    execution_time_ms: float = 0.0
    errors: list[str] = Field(default_factory=list)


class AuditQueryResponse(BaseModel):
    """Response from audit log query."""

    events: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("NOVA Utility Generator starting on %s:%d", settings.host, settings.port)
    app.state.generator = UtilityGenerator()
    app.state.validator = SecurityValidator()
    app.state.sandbox = SandboxExecutor()
    app.state.audit = UtilityAuditLog()
    yield
    logger.info("NOVA Utility Generator shutting down")


app = FastAPI(
    title="NOVA Utility Generator",
    description="Secure dynamic utility generation with defense-in-depth validation",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _parse_utility_type(type_str: str) -> UtilityType:
    """Parse a utility type string into a UtilityType enum.

    Args:
        type_str: String representation of utility type.

    Returns:
        UtilityType enum value.

    Raises:
        HTTPException: If the type string is invalid.
    """
    mapping = {
        "shell": UtilityType.SHELL_SCRIPT,
        "shell_script": UtilityType.SHELL_SCRIPT,
        "bash": UtilityType.SHELL_SCRIPT,
        "python": UtilityType.PYTHON_SCRIPT,
        "python_script": UtilityType.PYTHON_SCRIPT,
        "py": UtilityType.PYTHON_SCRIPT,
        "systemd": UtilityType.SYSTEMD_SERVICE,
        "systemd_service": UtilityType.SYSTEMD_SERVICE,
        "service": UtilityType.SYSTEMD_SERVICE,
        "timer": UtilityType.SYSTEMD_TIMER,
        "systemd_timer": UtilityType.SYSTEMD_TIMER,
        "cron": UtilityType.CRON_JOB,
        "cron_job": UtilityType.CRON_JOB,
        "desktop": UtilityType.DESKTOP_ENTRY,
        "desktop_entry": UtilityType.DESKTOP_ENTRY,
    }
    key = type_str.lower().strip()
    if key not in mapping:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown utility type: {type_str}. Supported: {list(mapping.keys())}",
        )
    return mapping[key]


def _result_to_response(result: GenerationResult) -> GenerateResponse:
    """Convert GenerationResult to GenerateResponse.

    Args:
        result: Internal generation result.

    Returns:
        API response model.
    """
    return GenerateResponse(
        success=result.success,
        status=result.status.value,
        utility_name=result.utility_name,
        utility_type=result.utility_type.name.lower(),
        content_hash=result.content_hash,
        install_path=str(result.install_path) if result.install_path else None,
        validation_passed=result.validation.passed if result.validation else None,
        sandbox_passed=result.sandbox_test.passed if result.sandbox_test else None,
        errors=result.errors,
        warnings=result.warnings,
        audit_event_id=result.audit_event_id,
    )


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> dict[str, Any]:
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "nova-utility",
        "version": "0.1.0",
        "sandbox_enforced": settings.enforce_sandbox,
    }


@app.get("/types")
async def list_types() -> dict[str, Any]:
    """List available utility types and their parameters."""
    library = app.state.generator.templates
    types_info: dict[str, Any] = {}
    for utype in library.list_types():
        tmpl = library.get(utype)
        types_info[utype.name.lower()] = {
            "description": tmpl.description,
            "extension": tmpl.file_extension,
            "parameters": [
                {
                    "name": p.name,
                    "description": p.description,
                    "type": p.type_hint,
                    "required": p.required,
                    "default": p.default,
                }
                for p in tmpl.parameters
            ],
        }
    return {"types": types_info}


@app.post("/generate", response_model=GenerateResponse)
async def generate_utility(request: GenerateRequest) -> GenerateResponse:
    """Generate a utility from template parameters.

    Runs the full pipeline: render → validate → sandbox test → sign → install.
    """
    try:
        utility_type = _parse_utility_type(request.utility_type)
    except HTTPException:
        raise

    result = await app.state.generator.generate(
        utility_type=utility_type,
        params=request.params,
        source_intent=request.source_intent,
        user_id=request.user_id,
        install=request.install,
        run_tests=request.run_tests,
    )
    return _result_to_response(result)


@app.post("/generate/shell", response_model=GenerateResponse)
async def generate_shell(request: ConvenienceGenerateRequest) -> GenerateResponse:
    """Convenience endpoint to generate a shell script."""
    result = await app.state.generator.generate_shell_script(
        name=request.params.get("name", "unnamed"),
        description=request.params.get("description", ""),
        intent=request.source_intent or "",
        user_logic=request.params.get("user_logic", ""),
        filesystem_cap=request.params.get("filesystem_cap", "ro"),
        network_cap=request.params.get("network_cap", "none"),
        sudo_cap=request.params.get("sudo_cap", "none"),
        install=request.install,
    )
    return _result_to_response(result)


@app.post("/generate/python", response_model=GenerateResponse)
async def generate_python(request: ConvenienceGenerateRequest) -> GenerateResponse:
    """Convenience endpoint to generate a Python script."""
    result = await app.state.generator.generate_python_script(
        name=request.params.get("name", "unnamed"),
        description=request.params.get("description", ""),
        intent=request.source_intent or "",
        user_functions=request.params.get("user_functions", ""),
        main_body=request.params.get("main_body", ""),
        argparse_body=request.params.get("argparse_body", ""),
        filesystem_cap=request.params.get("filesystem_cap", "ro"),
        network_cap=request.params.get("network_cap", "none"),
        subprocess_cap=request.params.get("subprocess_cap", "none"),
        install=request.install,
    )
    return _result_to_response(result)


@app.post("/validate", response_model=ValidateResponse)
async def validate_utility(request: ValidateRequest) -> ValidateResponse:
    """Validate existing utility content without generating."""
    result = app.state.validator.validate(request.content, request.utility_type)
    return ValidateResponse(
        passed=result.passed,
        utility_type=result.utility_type,
        content_hash=result.content_hash,
        critical_count=result.critical_count,
        error_count=result.error_count,
        warning_count=result.warning_count,
        violations=[
            {
                "severity": v.severity.value,
                "rule_id": v.rule_id,
                "message": v.message,
                "line": v.line,
                "column": v.column,
                "remediation": v.remediation,
            }
            for v in result.violations
        ],
        capabilities=result.capabilities,
    )


@app.post("/sandbox/test", response_model=SandboxTestResponse)
async def sandbox_test(request: SandboxTestRequest) -> SandboxTestResponse:
    """Run a sandboxed execution test on script content."""
    utility_type = _parse_utility_type(request.utility_type)
    result = await app.state.generator._run_sandbox_test(utility_type, request.content)
    return SandboxTestResponse(
        passed=result.passed,
        stdout=result.stdout,
        stderr=result.stderr,
        return_code=result.return_code,
        execution_time_ms=result.execution_time_ms,
        errors=result.errors,
    )


@app.get("/audit/events")
async def audit_events(
    utility_name: str | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AuditQueryResponse:
    """Query the audit log."""
    events = app.state.audit.get_events(
        utility_name=utility_name,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return AuditQueryResponse(events=events, total=len(events))


@app.get("/audit/stats")
async def audit_stats() -> dict[str, Any]:
    """Get audit statistics."""
    return app.state.audit.get_statistics()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Run the FastAPI service with uvicorn."""
    import uvicorn

    uvicorn.run(
        "nova_utility.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level="info" if not settings.debug else "debug",
    )


if __name__ == "__main__":
    main()
