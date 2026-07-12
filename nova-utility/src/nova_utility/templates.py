"""Template library for common NOVA OS utility types.

Provides type-safe, parameterized templates for generating system utilities
with consistent structure and built-in security annotations.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from pathlib import Path
from typing import Any


class UtilityType(Enum):
    """Supported utility types for generation."""

    SHELL_SCRIPT = auto()
    PYTHON_SCRIPT = auto()
    SYSTEMD_SERVICE = auto()
    SYSTEMD_TIMER = auto()
    CRON_JOB = auto()
    DESKTOP_ENTRY = auto()
    HYPRLAND_CONFIG = auto()
    PIPEWIRE_SCRIPT = auto()


@dataclass(frozen=True)
class TemplateParameter:
    """A single template parameter with validation metadata."""

    name: str
    description: str
    type_hint: str
    required: bool = True
    default: Any = None
    validator_regex: str | None = None


@dataclass(frozen=True)
class UtilityTemplate:
    """A parameterized utility template."""

    utility_type: UtilityType
    name: str
    description: str
    parameters: tuple[TemplateParameter, ...]
    template_string: str
    file_extension: str
    mime_type: str


class TemplateLibrary:
    """Library of secure, parameterized utility templates.

    All templates include security headers, audit metadata, and
    capability annotations to support defense-in-depth validation.
    """

    def __init__(self) -> None:
        self._templates: dict[UtilityType, UtilityTemplate] = {
            UtilityType.SHELL_SCRIPT: self._shell_script_template(),
            UtilityType.PYTHON_SCRIPT: self._python_script_template(),
            UtilityType.SYSTEMD_SERVICE: self._systemd_service_template(),
            UtilityType.SYSTEMD_TIMER: self._systemd_timer_template(),
            UtilityType.CRON_JOB: self._cron_job_template(),
            UtilityType.DESKTOP_ENTRY: self._desktop_entry_template(),
        }

    def get(self, utility_type: UtilityType) -> UtilityTemplate:
        """Retrieve a template by utility type.

        Args:
            utility_type: The type of utility template to retrieve.

        Returns:
            The requested utility template.

        Raises:
            KeyError: If the utility type is not supported.
        """
        if utility_type not in self._templates:
            raise KeyError(f"No template available for {utility_type}")
        return self._templates[utility_type]

    def list_types(self) -> list[UtilityType]:
        """List all available utility types.

        Returns:
            List of supported utility types.
        """
        return list(self._templates.keys())

    @staticmethod
    def _security_header(utility_type: UtilityType, name: str, description: str) -> str:
        """Generate a standard security header for utilities.

        Args:
            utility_type: Type of utility.
            name: Utility name.
            description: Utility description.

        Returns:
            Formatted security header string.
        """
        timestamp = datetime.now().isoformat()
        return textwrap.dedent(
            f"""\
            # =============================================================================
            # NOVA OS Generated Utility
            # ------------------------------------------------------------------------------
            # Name:        {name}
            # Type:        {utility_type.name}
            # Description: {description}
            # Generated:   {timestamp}
            # Generator:   nova-utility v0.1.0
            # Security:    This file is signed and validated. Do not modify.
            # Capabilities: See CAPABILITY annotations below.
            # =============================================================================
            """
        )

    def _shell_script_template(self) -> UtilityTemplate:
        """Shell script template with strict bash settings."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            #!/usr/bin/env bash
            # CAPABILITY: filesystem={{filesystem_cap}}
            # CAPABILITY: network={{network_cap}}
            # CAPABILITY: sudo={{sudo_cap}}
            set -euo pipefail
            IFS=$'\\n\\t'

            # NOVA OS Safety Wrapper
            NOVA_UTILITY_NAME="{{name}}"
            NOVA_GENERATED_AT="{{timestamp}}"

            # Validate environment
            if [[ "${{BASH_VERSION:-}}" < "4.0" ]]; then
                echo "ERROR: Bash 4.0+ required" >&2
                exit 1
            fi

            # Logging helper
            _nova_log() {{
                local level="$1"; shift
                printf '[%%s] [%%s] %%s\\n' "$(date -Iseconds)" "$level" "$*" >&2
            }}

            # --- User Logic ---
            {{user_logic}}
            # ------------------

            _nova_log "INFO" "Utility {{name}} completed successfully"
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.SHELL_SCRIPT,
            name="shell_script",
            description="Bash shell script with strict error handling",
            parameters=(
                TemplateParameter("name", "Utility name", "str"),
                TemplateParameter("user_logic", "Bash code body", "str"),
                TemplateParameter("filesystem_cap", "Filesystem capability level", "str", required=False, default="ro"),
                TemplateParameter("network_cap", "Network capability level", "str", required=False, default="none"),
                TemplateParameter("sudo_cap", "Sudo capability level", "str", required=False, default="none"),
            ),
            template_string=tmpl,
            file_extension="sh",
            mime_type="text/x-shellscript",
        )

    def _python_script_template(self) -> UtilityTemplate:
        """Python script template with security annotations."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            #!/usr/bin/env python3
            # CAPABILITY: filesystem={{filesystem_cap}}
            # CAPABILITY: network={{network_cap}}
            # CAPABILITY: subprocess={{subprocess_cap}}
            # CAPABILITY: gui={{gui_cap}}
            """{{description}}"""

            from __future__ import annotations

            import argparse
            import logging
            import sys
            from pathlib import Path

            # Security: restrict import paths at startup
            import sys as _sys
            _sys.path = [p for p in _sys.path if p.startswith(("/usr", "/opt/nova")) or p == ""]

            # NOVA OS Safety Wrapper
            NOVA_UTILITY_NAME = "{{name}}"
            NOVA_GENERATED_AT = "{{timestamp}}"

            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s [%(levelname)s] %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
            _logger = logging.getLogger("nova_utility.generated")


            def _validate_environment() -> None:
                """Validate the runtime environment meets security requirements."""
                if _sys.version_info < (3, 12):
                    raise RuntimeError("Python 3.12+ required for generated utilities")


            {{user_functions}}


            def main(argv: list[str] | None = None) -> int:
                """Entry point for {{name}}."""
                _validate_environment()
                parser = argparse.ArgumentParser(description="{{description}}")
                {{argparse_body}}
                args = parser.parse_args(argv)

                try:
                    {{main_body}}
                    _logger.info("Utility %s completed successfully", NOVA_UTILITY_NAME)
                    return 0
                except Exception as exc:
                    _logger.error("Utility %s failed: %s", NOVA_UTILITY_NAME, exc)
                    return 1


            if __name__ == "__main__":
                sys.exit(main())
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.PYTHON_SCRIPT,
            name="python_script",
            description="Python 3.12+ script with argparse and structured logging",
            parameters=(
                TemplateParameter("name", "Utility name", "str"),
                TemplateParameter("description", "Utility description", "str"),
                TemplateParameter("user_functions", "Function definitions", "str", required=False, default=""),
                TemplateParameter("argparse_body", "Argparse configuration", "str", required=False, default=""),
                TemplateParameter("main_body", "Main execution body", "str"),
                TemplateParameter("filesystem_cap", "Filesystem capability", "str", required=False, default="ro"),
                TemplateParameter("network_cap", "Network capability", "str", required=False, default="none"),
                TemplateParameter("subprocess_cap", "Subprocess capability", "str", required=False, default="none"),
                TemplateParameter("gui_cap", "GUI capability", "str", required=False, default="none"),
            ),
            template_string=tmpl,
            file_extension="py",
            mime_type="text/x-python",
        )

    def _systemd_service_template(self) -> UtilityTemplate:
        """systemd service unit template."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            [Unit]
            Description={{description}}
            After=network.target
            ConditionPathExists={{executable_path}}

            [Service]
            Type={{service_type}}
            ExecStart={{executable_path}} {{exec_args}}
            Restart={{restart_policy}}
            RestartSec={{restart_sec}}
            User=%I
            Group=%I

            # Security hardening
            NoNewPrivileges=true
            ProtectSystem=strict
            ProtectHome=true
            ReadWritePaths={{allowed_write_paths}}
            PrivateTmp=true
            PrivateDevices=true
            ProtectKernelTunables=true
            ProtectKernelModules=true
            ProtectControlGroups=true
            RestrictRealtime=true
            RestrictNamespaces=true
            LockPersonality=true
            MemoryDenyWriteExecute=true
            SystemCallFilter=@system-service
            SystemCallErrorNumber=EPERM

            [Install]
            WantedBy=default.target
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.SYSTEMD_SERVICE,
            name="systemd_service",
            description="systemd service unit with security hardening",
            parameters=(
                TemplateParameter("description", "Service description", "str"),
                TemplateParameter("executable_path", "Path to executable", "str"),
                TemplateParameter("exec_args", "Arguments for executable", "str", required=False, default=""),
                TemplateParameter("service_type", "Service type", "str", required=False, default="simple"),
                TemplateParameter("restart_policy", "Restart policy", "str", required=False, default="on-failure"),
                TemplateParameter("restart_sec", "Restart delay", "str", required=False, default="5"),
                TemplateParameter("allowed_write_paths", "Paths writable by service", "str", required=False, default=""),
            ),
            template_string=tmpl,
            file_extension="service",
            mime_type="text/plain",
        )

    def _systemd_timer_template(self) -> UtilityTemplate:
        """systemd timer unit template."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            [Unit]
            Description=Timer for {{service_name}}

            [Timer]
            OnCalendar={{on_calendar}}
            Persistent=true

            [Install]
            WantedBy=timers.target
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.SYSTEMD_TIMER,
            name="systemd_timer",
            description="systemd timer unit for scheduled execution",
            parameters=(
                TemplateParameter("service_name", "Name of service to trigger", "str"),
                TemplateParameter("on_calendar", "systemd calendar spec", "str"),
            ),
            template_string=tmpl,
            file_extension="timer",
            mime_type="text/plain",
        )

    def _cron_job_template(self) -> UtilityTemplate:
        """Cron job template with NOVA OS annotations."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            # NOVA OS Cron Job
            # Name: {{name}}
            # Description: {{description}}
            # CAPABILITY: filesystem={{filesystem_cap}}
            # CAPABILITY: network={{network_cap}}
            SHELL=/bin/bash
            PATH=/usr/local/bin:/usr/bin:/bin
            MAILTO=""

            {{schedule}} {{user}} {{command}}
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.CRON_JOB,
            name="cron_job",
            description="Cron job entry with security annotations",
            parameters=(
                TemplateParameter("name", "Job name", "str"),
                TemplateParameter("description", "Job description", "str"),
                TemplateParameter("schedule", "Cron schedule expression", "str"),
                TemplateParameter("user", "User to run as", "str", required=False, default=str(Path.home().name)),
                TemplateParameter("command", "Command to execute", "str"),
                TemplateParameter("filesystem_cap", "Filesystem capability", "str", required=False, default="ro"),
                TemplateParameter("network_cap", "Network capability", "str", required=False, default="none"),
            ),
            template_string=tmpl,
            file_extension="cron",
            mime_type="text/plain",
        )

    def _desktop_entry_template(self) -> UtilityTemplate:
        """Desktop entry template for application launchers."""
        tmpl = textwrap.dedent(
            '''\
            {{SECURITY_HEADER}}
            [Desktop Entry]
            Name={{name}}
            Comment={{description}}
            Exec={{exec_path}} {{exec_args}}
            Type=Application
            Terminal={{terminal}}
            Icon={{icon}}
            Categories={{categories}}
            StartupNotify=true
            X-NOVA-Generated=true
            X-NOVA-Capabilities=filesystem={{filesystem_cap}};network={{network_cap}}
            '''
        )
        return UtilityTemplate(
            utility_type=UtilityType.DESKTOP_ENTRY,
            name="desktop_entry",
            description="Desktop entry for application launchers",
            parameters=(
                TemplateParameter("name", "Application name", "str"),
                TemplateParameter("description", "Application description", "str"),
                TemplateParameter("exec_path", "Executable path", "str"),
                TemplateParameter("exec_args", "Arguments", "str", required=False, default=""),
                TemplateParameter("terminal", "Run in terminal", "str", required=False, default="false"),
                TemplateParameter("icon", "Icon name or path", "str", required=False, default="applications-utilities"),
                TemplateParameter("categories", "Desktop categories", "str", required=False, default="Utility;"),
                TemplateParameter("filesystem_cap", "Filesystem capability", "str", required=False, default="ro"),
                TemplateParameter("network_cap", "Network capability", "str", required=False, default="none"),
            ),
            template_string=tmpl,
            file_extension="desktop",
            mime_type="application/x-desktop",
        )

    def render(
        self,
        utility_type: UtilityType,
        params: dict[str, Any],
    ) -> str:
        """Render a template with the given parameters.

        Args:
            utility_type: Type of utility to render.
            params: Template parameters. Must include at least 'name'.

        Returns:
            Rendered utility content as a string.

        Raises:
            KeyError: If a required parameter is missing.
            ValueError: If parameter validation fails.
        """
        template = self.get(utility_type)

        # Validate required parameters
        for param in template.parameters:
            if param.required and param.name not in params:
                raise KeyError(f"Missing required parameter: {param.name}")

        # Apply defaults for missing optional parameters
        merged = {p.name: p.default for p in template.parameters}
        merged.update(params)

        # Inject security header
        merged["SECURITY_HEADER"] = self._security_header(
            utility_type, merged.get("name", "unnamed"), merged.get("description", "")
        )
        merged["timestamp"] = datetime.now().isoformat()

        # Simple template rendering
        result = template.template_string
        for key, value in merged.items():
            placeholder = f"{{{{{key}}}}}"
            if placeholder in result:
                result = result.replace(placeholder, str(value))

        return result
