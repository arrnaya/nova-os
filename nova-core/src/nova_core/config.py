"""Pydantic-settings for NOVA OS configuration.

All services read from this single configuration module. Values are loaded from
environment variables (prefixed with NOVA_) and fall back to sensible defaults.
"""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """NOVA OS core configuration."""

    model_config = SettingsConfigDict(
        env_prefix="NOVA_",
        env_file=".env",
        extra="ignore",
    )

    # Service ports
    core_port: int = Field(default=8765, description="FastAPI port for nova-core")
    voice_port: int = Field(default=8766, description="WebSocket voice port")
    screen_port: int = Field(default=8767, description="Screen service port")
    exec_port: int = Field(default=8768, description="Execution service port")
    performance_port: int = Field(default=8769, description="Performance optimizer service port")
    utility_port: int = Field(default=8770, description="Utility generator service port")
    upgrade_port: int = Field(default=8771, description="Self-upgrade service port")

    # AI backends
    ollama_host: str = Field(default="http://localhost:11434", description="Ollama API host")
    porcupine_key: str = Field(default="", description="Picovoice access key for wake word")
    anthropic_api_key: str = Field(default="", description="Anthropic API key")

    debug: bool = Field(default=False, description="Debug mode")

    # Model names
    primary_model: str = Field(default="nova-brain", description="Primary local model")
    fast_model: str = Field(default="llama3.2:3b-instruct-q8_0", description="Fast local model")
    code_model: str = Field(default="qwen2.5-coder:32b-instruct-q4_K_M", description="Code model")
    vision_model: str = Field(default="llava:34b-v1.6-q4_K_M", description="Vision model")
    embedding_model: str = Field(default="nomic-embed-text", description="Embedding model")
    cloud_model: str = Field(default="claude-sonnet-4-6", description="Cloud model")

    # Routing
    prefer_local: bool = Field(default=True, description="Prefer local models")
    cloud_threshold: str = Field(default="complex", description="When to use cloud: complex | always | never")
    require_internet_for_cloud: bool = Field(default=True, description="Require internet for cloud")

    # Voice
    wake_words: list[str] = Field(default_factory=lambda: ["hey nova", "nova"], description="Wake words")
    stt_model: str = Field(default="large-v3", description="STT model")
    tts_voice: str = Field(default="af_nova", description="TTS voice")
    tts_speed: float = Field(default=1.0, description="TTS speed")
    mic_device: str = Field(default="default", description="Microphone device")

    # Screen
    capture_interval: float = Field(default=3.0, description="Screen capture interval in seconds")
    enable_vision: bool = Field(default=True, description="Enable vision analysis")
    store_screenshots: bool = Field(default=False, description="Store raw screenshots")

    # Privacy
    local_only: bool = Field(default=True, description="Local only mode")
    allowed_cloud_data: list[str] = Field(default_factory=list, description="Allowed cloud data types")
    encrypt_context_store: bool = Field(default=True, description="Encrypt context store")
    audit_all_actions: bool = Field(default=True, description="Audit all actions")

    # OS Awareness — refresh intervals in seconds
    os_resource_interval: float = Field(default=5.0, description="Resource monitor refresh interval")
    os_process_interval: float = Field(default=30.0, description="Process monitor refresh interval")
    os_security_interval: float = Field(default=300.0, description="Security monitor refresh interval")
    os_hardware_interval: float = Field(default=15.0, description="Hardware monitor refresh interval")
    os_enable_security_checks: bool = Field(default=True, description="Enable security posture monitoring")
    os_enable_hardware_checks: bool = Field(default=True, description="Enable hardware health monitoring")

    # Upgrade / self-update
    upgrade_channel: str = Field(default="stable", description="Update channel: stable | beta | nightly")
    upgrade_manifest_url: str = Field(default="https://updates.nova-os.io/manifest.json", description="HTTPS URL to update manifest")
    upgrade_check_interval_hours: int = Field(default=24, description="Hours between automatic update checks")
    upgrade_port: int = Field(default=8771, description="Self-upgrade service port (used by upgrade router)")

    # Paths
    nova_home: Path = Field(default=Path.home() / ".nova", description="NOVA home directory")
    models_dir: Path = Field(default=Path("/opt/nova/models"), description="Models directory")
    log_dir: Path = Field(default=Path.home() / ".nova" / "logs", description="Log directory")


settings = Settings()
