"""Core utility generation engine for NOVA OS.

Orchestrates the full utility lifecycle:
1. Template selection and parameter validation
2. Content rendering
3. Security validation (static analysis)
4. Sandboxed execution testing
5. Digital signing
6. Installation and registration
7. Audit logging
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from nova_utility.audit import UtilityAuditLog
from nova_utility.config import settings
from nova_utility.sandbox import SandboxExecutor, SandboxResult
from nova_utility.templates import TemplateLibrary, UtilityType
from nova_utility.validator import SecurityValidator, ValidationResult

logger = logging.getLogger("nova_utility.generator")


class GenerationStatus(Enum):
    """Status of a utility generation pipeline."""

    PENDING = "pending"
    RENDERED = "rendered"
    VALIDATED = "validated"
    TESTED = "tested"
    SIGNED = "signed"
    INSTALLED = "installed"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass
class GenerationResult:
    """Result of the full utility generation pipeline."""

    success: bool
    status: GenerationStatus
    utility_name: str
    utility_type: UtilityType
    content: str | None = None
    content_hash: str | None = None
    install_path: Path | None = None
    validation: ValidationResult | None = None
    sandbox_test: SandboxResult | None = None
    audit_event_id: int | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add_error(self, message: str) -> None:
        """Add an error message."""
        self.errors.append(message)
        self.success = False
        if self.status != GenerationStatus.BLOCKED:
            self.status = GenerationStatus.FAILED

    def add_warning(self, message: str) -> None:
        """Add a warning message."""
        self.warnings.append(message)
        """Add an error message."""
        self.errors.append(message)
        self.success = False
        if self.status != GenerationStatus.BLOCKED:
            self.status = GenerationStatus.FAILED
        """Add an error message."""
        self.errors.append(message)
        self.success = False
        self.status = GenerationStatus.FAILED

    def add_warning(self, message: str) -> None:
        """Add a warning message."""
        self.warnings.append(message)


class UtilityGenerator:
    """Core utility generation engine with defense-in-depth security.

    Example:
        >>> gen = UtilityGenerator()
        >>> result = await gen.generate(
        ...     utility_type=UtilityType.SHELL_SCRIPT,
        ...     params={
        ...         "name": "backup_photos",
        ...         "user_logic": "rsync -av ~/Photos /mnt/external/Photos",
        ...         "filesystem_cap": "rw",
        ...     },
        ...     source_intent="backup photos to external drive",
        ... )
    """

    def __init__(self) -> None:
        self.templates = TemplateLibrary()
        self.validator = SecurityValidator()
        self.sandbox = SandboxExecutor()
        self.audit = UtilityAuditLog()
        self._ensure_directories()

    def _ensure_directories(self) -> None:
        """Create required directories if they don't exist."""
        settings.utility_dir.mkdir(parents=True, exist_ok=True)
        settings.sandbox_dir.mkdir(parents=True, exist_ok=True)
        settings.signing_key_path.parent.mkdir(parents=True, exist_ok=True)

    async def generate(
        self,
        utility_type: UtilityType,
        params: dict[str, Any],
        source_intent: str | None = None,
        user_id: str | None = None,
        install: bool = False,
        run_tests: bool = True,
    ) -> GenerationResult:
        """Run the full generation pipeline.

        Args:
            utility_type: Type of utility to generate.
            params: Template parameters.
            source_intent: Original user intent for audit logging.
            user_id: User ID for audit logging.
            install: Whether to install the utility after generation.
            run_tests: Whether to run sandboxed execution tests.

        Returns:
            GenerationResult with full pipeline outcome.
        """
        name = params.get("name", "unnamed")
        result = GenerationResult(
            success=True,
            status=GenerationStatus.PENDING,
            utility_name=name,
            utility_type=utility_type,
        )

        try:
            # Step 1: Render template
            content = self.templates.render(utility_type, params)
            result.content = content
            result.content_hash = hashlib.sha256(content.encode()).hexdigest()
            result.status = GenerationStatus.RENDERED

            # Step 2: Validate
            validation = self.validator.validate(
                content,
                utility_type.name.lower(),
                expected_capabilities=self._extract_capabilities(params),
            )
            result.validation = validation

            if validation.critical_count > 0:
                result.status = GenerationStatus.BLOCKED
                result.success = False
                result.add_error(
                    f"Generation blocked: {validation.critical_count} critical security violations"
                )
                for v in validation.violations:
                    if v.severity.value == "critical":
                        result.add_error(f"[{v.rule_id}] {v.message}")
                await self._log_result(result, source_intent, user_id)
                return result

            if validation.error_count > 0:
                result.add_warning(
                    f"Validation found {validation.error_count} errors"
                )

            result.status = GenerationStatus.VALIDATED

            # Step 3: Sandbox test
            if run_tests:
                sandbox_result = await self._run_sandbox_test(utility_type, content)
                result.sandbox_test = sandbox_result
                if not sandbox_result.passed:
                    result.add_warning(
                        f"Sandbox test failed: {'; '.join(sandbox_result.errors)}"
                    )
                else:
                    result.status = GenerationStatus.TESTED

            # Step 4: Sign (if enabled)
            if settings.require_signature:
                # Signing is a placeholder for Ed25519 integration
                # In production, this would use cryptography.hazmat.primitives.asymmetric.ed25519
                result.add_warning("Digital signing is configured but not yet implemented")

            # Step 5: Install (if requested and safe)
            if install and result.success and validation.passed:
                install_result = self._install_utility(utility_type, name, content)
                if install_result:
                    result.install_path = install_result
                    result.status = GenerationStatus.INSTALLED
                else:
                    result.add_error("Installation failed")

            await self._log_result(result, source_intent, user_id)
            return result

        except Exception as exc:
            result.add_error(f"Generation pipeline error: {exc}")
            logger.exception("Generation pipeline failed")
            await self._log_result(result, source_intent, user_id)
            return result

    async def generate_shell_script(
        self,
        name: str,
        description: str,
        intent: str,
        user_logic: str,
        filesystem_cap: str = "ro",
        network_cap: str = "none",
        sudo_cap: str = "none",
        install: bool = False,
    ) -> GenerationResult:
        """Convenience method to generate a shell script.

        Args:
            name: Utility name.
            description: Short description.
            intent: Original user intent.
            user_logic: Bash code body.
            filesystem_cap: Filesystem capability level.
            network_cap: Network capability level.
            sudo_cap: Sudo capability level.
            install: Whether to install.

        Returns:
            GenerationResult.
        """
        return await self.generate(
            utility_type=UtilityType.SHELL_SCRIPT,
            params={
                "name": name,
                "description": description,
                "user_logic": user_logic,
                "filesystem_cap": filesystem_cap,
                "network_cap": network_cap,
                "sudo_cap": sudo_cap,
            },
            source_intent=intent,
            install=install,
        )

    async def generate_python_script(
        self,
        name: str,
        description: str,
        intent: str,
        user_functions: str,
        main_body: str,
        argparse_body: str = "",
        filesystem_cap: str = "ro",
        network_cap: str = "none",
        subprocess_cap: str = "none",
        install: bool = False,
    ) -> GenerationResult:
        """Convenience method to generate a Python script.

        Args:
            name: Utility name.
            description: Short description.
            intent: Original user intent.
            user_functions: Function definitions.
            main_body: Main execution body.
            argparse_body: Argparse configuration code.
            filesystem_cap: Filesystem capability.
            network_cap: Network capability.
            subprocess_cap: Subprocess capability.
            install: Whether to install.

        Returns:
            GenerationResult.
        """
        return await self.generate(
            utility_type=UtilityType.PYTHON_SCRIPT,
            params={
                "name": name,
                "description": description,
                "user_functions": user_functions,
                "main_body": main_body,
                "argparse_body": argparse_body,
                "filesystem_cap": filesystem_cap,
                "network_cap": network_cap,
                "subprocess_cap": subprocess_cap,
            },
            source_intent=intent,
            install=install,
        )

    async def generate_systemd_service(
        self,
        name: str,
        description: str,
        intent: str,
        executable_path: str,
        exec_args: str = "",
        allowed_write_paths: str = "",
        install: bool = False,
    ) -> GenerationResult:
        """Convenience method to generate a systemd service.

        Args:
            name: Service name.
            description: Service description.
            intent: Original user intent.
            executable_path: Path to the executable.
            exec_args: Arguments for the executable.
            allowed_write_paths: Writable paths.
            install: Whether to install.

        Returns:
            GenerationResult.
        """
        return await self.generate(
            utility_type=UtilityType.SYSTEMD_SERVICE,
            params={
                "description": description,
                "executable_path": executable_path,
                "exec_args": exec_args,
                "allowed_write_paths": allowed_write_paths,
            },
            source_intent=intent,
            install=install,
        )

    async def _run_sandbox_test(
        self, utility_type: UtilityType, content: str
    ) -> SandboxResult:
        """Run appropriate sandbox test based on utility type.

        Args:
            utility_type: Type of utility.
            content: Utility content.

        Returns:
            SandboxResult.
        """
        if utility_type == UtilityType.SHELL_SCRIPT:
            return await self.sandbox.test_shell_script(content)
        elif utility_type == UtilityType.PYTHON_SCRIPT:
            return await self.sandbox.test_python_script(content)
        elif utility_type in (UtilityType.SYSTEMD_SERVICE, UtilityType.SYSTEMD_TIMER):
            # systemd units are not directly executable; syntax check only
            return await self.sandbox.validate_syntax_only(
                content, utility_type.name.lower()
            )
        else:
            return SandboxResult(passed=True)

    def _install_utility(
        self, utility_type: UtilityType, name: str, content: str
    ) -> Path | None:
        """Install a generated utility to the appropriate location.

        Args:
            utility_type: Type of utility.
            name: Utility name.
            content: Utility content.

        Returns:
            Path to installed file, or None on failure.
        """
        try:
            template = self.templates.get(utility_type)
            filename = f"{name}.{template.file_extension}"
            install_path = settings.utility_dir / filename

            # Atomic write
            temp_path = install_path.with_suffix(".tmp")
            temp_path.write_text(content, encoding="utf-8")
            temp_path.replace(install_path)

            # Make executable for scripts
            if utility_type in (
                UtilityType.SHELL_SCRIPT,
                UtilityType.PYTHON_SCRIPT,
            ):
                install_path.chmod(0o755)

            logger.info("Installed utility to %s", install_path)
            return install_path

        except OSError as exc:
            logger.error("Installation failed: %s", exc)
            return None

    async def _log_result(
        self,
        result: GenerationResult,
        source_intent: str | None,
        user_id: str | None,
    ) -> None:
        """Log the generation result to the audit database.

        Args:
            result: Generation result.
            source_intent: Original user intent.
            user_id: User ID.
        """
        status = "success" if result.success else "failure"
        if result.status == GenerationStatus.BLOCKED:
            status = "blocked"

        details: dict[str, Any] = {
            "status": result.status.value,
            "warnings": result.warnings,
            "errors": result.errors,
        }
        if result.validation:
            details["validation"] = {
                "passed": result.validation.passed,
                "critical": result.validation.critical_count,
                "errors": result.validation.error_count,
                "warnings": result.validation.warning_count,
            }
        if result.sandbox_test:
            details["sandbox"] = {
                "passed": result.sandbox_test.passed,
                "return_code": result.sandbox_test.return_code,
                "execution_time_ms": result.sandbox_test.execution_time_ms,
            }

        event_id = self.audit.log_event(
            event_type="generate",
            utility_name=result.utility_name,
            utility_type=result.utility_type.name.lower(),
            content_hash=result.content_hash or "",
            status=status,
            source_intent=source_intent,
            user_id=user_id,
            details=details,
        )
        result.audit_event_id = event_id

    @staticmethod
    def _extract_capabilities(params: dict[str, Any]) -> dict[str, str]:
        """Extract capability settings from template parameters.

        Args:
            params: Template parameters.

        Returns:
            Dictionary of capability name -> value.
        """
        caps: dict[str, str] = {}
        for key in ("filesystem_cap", "network_cap", "sudo_cap", "subprocess_cap", "gui_cap"):
            if key in params:
                caps[key.replace("_cap", "")] = str(params[key])
        return caps
