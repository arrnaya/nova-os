"""Pydantic settings for the NOVA Utility Generator service."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """NOVA Utility Generator configuration."""

    model_config = SettingsConfigDict(
        env_prefix="NOVA_UTILITY_",
        env_file=".env",
        extra="ignore",
    )

    # Service
    port: int = Field(default=8769, description="FastAPI port for nova-utility")
    host: str = Field(default="127.0.0.1", description="Bind host")
    debug: bool = Field(default=False, description="Debug mode")

    # Paths
    nova_home: Path = Field(default=Path.home() / ".nova", description="NOVA home directory")
    utility_dir: Path = Field(
        default=Path.home() / ".nova" / "utilities",
        description="Directory for generated utilities",
    )
    sandbox_dir: Path = Field(
        default=Path.home() / ".nova" / "sandbox",
        description="Sandbox working directory",
    )
    audit_db_path: Path = Field(
        default=Path.home() / ".nova" / "utility_audit.db",
        description="Audit database path",
    )

    # Security
    max_script_size: int = Field(default=65536, description="Maximum generated script size in bytes")
    max_execution_time: int = Field(default=30, description="Max sandbox execution time in seconds")
    allow_shell_scripts: bool = Field(default=True, description="Allow shell script generation")
    allow_python_scripts: bool = Field(default=True, description="Allow Python script generation")
    allow_systemd_services: bool = Field(default=True, description="Allow systemd service generation")
    allow_cron_jobs: bool = Field(default=True, description="Allow cron job generation")
    require_signature: bool = Field(default=True, description="Require Ed25519 signature on generated utilities")
    enforce_sandbox: bool = Field(default=True, description="Enforce sandboxed execution testing")
    enable_ast_scan: bool = Field(default=True, description="Enable AST-based Python security scanning")
    enable_shellcheck: bool = Field(default=True, description="Enable shellcheck for shell scripts")

    # Signing
    signing_key_path: Path = Field(
        default=Path.home() / ".nova" / "keys" / "utility_signing.key",
        description="Path to Ed25519 signing key",
    )

    # Capabilities
    allowed_network_hosts: list[str] = Field(
        default_factory=list,
        description="Allowed network hosts for generated utilities (empty = none)",
    )
    allowed_write_paths: list[Path] = Field(
        default_factory=lambda: [Path.home() / ".nova" / "utilities"],
        description="Allowed write paths for generated utilities",
    )


settings = Settings()
