"""GPU memory and compute management for NOVA OS.

Provides VRAM monitoring, model layer offloading decisions, and GPU compute
scheduling. All operations are read-only or use safe Ollama API calls.
No direct GPU memory manipulation is performed.

Security notes:
    - Only communicates with local Ollama API (localhost)
    - No privilege escalation required
    - All model operations are logged to audit trail
    - VRAM thresholds are hard-capped by configuration
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final

import httpx

from nova_core.config import settings as nova_settings

from .config import perf_settings
from .exceptions import OptimizationError, ResourceAccessError
from .models import GPUStats, ModelAllocation, OptimizationAction, Severity, ActionType

logger: Final = logging.getLogger("nova_performance.gpu")


class GPUMemoryManager:
    """Manages GPU memory allocation and model offloading decisions.

    Monitors VRAM usage across all detected NVIDIA GPUs and coordinates
    with Ollama to adjust model layer offloading when memory pressure
    is detected. Maintains a registry of active model allocations.
    """

    OLLAMA_HOST: Final[str] = nova_settings.ollama_host
    DEFAULT_MODELS: Final[list[str]] = [
        "nova-brain",
        "llama3.3:70b-instruct-q4_K_M",
        "llama3.2:3b-instruct-q8_0",
        "qwen2.5-coder:32b-instruct-q4_K_M",
        "llava:34b-v1.6-q4_K_M",
    ]

    def __init__(self) -> None:
        """Initialize the GPU memory manager."""
        self._active_models: dict[str, ModelAllocation] = {}
        self._offload_in_progress = False
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Lazy-initialize the HTTP client with safe timeouts."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.OLLAMA_HOST,
                timeout=httpx.Timeout(10.0, connect=5.0),
                limits=httpx.Limits(max_connections=4),
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client and release resources."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    # ── VRAM Analysis ─────────────────────────────────────────────────

    def assess_vram_pressure(self, gpu_stats: list[GPUStats]) -> Severity:
        """Assess overall VRAM pressure across all GPUs.

        Args:
            gpu_stats: Current GPU statistics from ResourceMonitor.

        Returns:
            Severity level based on the most constrained GPU.
        """
        if not gpu_stats:
            return Severity.NORMAL

        severities = [self._single_gpu_pressure(g) for g in gpu_stats]
        if Severity.EMERGENCY in severities:
            return Severity.EMERGENCY
        if Severity.CRITICAL in severities:
            return Severity.CRITICAL
        if Severity.WARNING in severities:
            return Severity.WARNING
        return Severity.NORMAL

    def _single_gpu_pressure(self, gpu: GPUStats) -> Severity:
        """Determine VRAM pressure for a single GPU."""
        if gpu.vram_used_mb >= perf_settings.gpu_vram_critical_mb:
            return Severity.CRITICAL
        if gpu.vram_used_mb >= perf_settings.gpu_vram_warning_mb:
            return Severity.WARNING
        return Severity.NORMAL

    def get_gpu_recommendation(self, gpu_stats: list[GPUStats]) -> list[OptimizationAction]:
        """Generate GPU optimization recommendations without executing.

        Args:
            gpu_stats: Current GPU statistics.

        Returns:
            List of recommended actions sorted by priority.
        """
        actions: list[OptimizationAction] = []
        if not gpu_stats:
            return actions

        for gpu in gpu_stats:
            if gpu.vram_used_mb >= perf_settings.gpu_vram_critical_mb:
                actions.append(
                    OptimizationAction(
                        timestamp=gpu.timestamp,
                        action_type=ActionType.OFFLOAD_LAYERS,
                        severity=Severity.CRITICAL,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} VRAM critically low: "
                            f"{gpu.vram_used_mb}MB / {gpu.vram_total_mb}MB used"
                        ),
                        previous_value=str(gpu.vram_used_mb),
                        new_value=str(perf_settings.gpu_vram_warning_mb),
                    )
                )
            elif gpu.vram_used_mb >= perf_settings.gpu_vram_warning_mb:
                actions.append(
                    OptimizationAction(
                        timestamp=gpu.timestamp,
                        action_type=ActionType.THROTTLE_MODEL,
                        severity=Severity.WARNING,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} VRAM usage high: "
                            f"{gpu.vram_used_mb}MB / {gpu.vram_total_mb}MB used"
                        ),
                        previous_value=str(gpu.vram_used_mb),
                        new_value=str(perf_settings.gpu_vram_warning_mb),
                    )
                )

            if gpu.temperature_c >= perf_settings.gpu_temp_critical_c:
                actions.append(
                    OptimizationAction(
                        timestamp=gpu.timestamp,
                        action_type=ActionType.EMERGENCY_THROTTLE,
                        severity=Severity.CRITICAL,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} temperature critical: "
                            f"{gpu.temperature_c}°C"
                        ),
                        previous_value=str(gpu.temperature_c),
                        new_value=str(perf_settings.gpu_temp_critical_c),
                    )
                )
            elif gpu.temperature_c >= perf_settings.gpu_temp_warning_c:
                actions.append(
                    OptimizationAction(
                        timestamp=gpu.timestamp,
                        action_type=ActionType.THROTTLE_MODEL,
                        severity=Severity.WARNING,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} temperature elevated: "
                            f"{gpu.temperature_c}°C"
                        ),
                        previous_value=str(gpu.temperature_c),
                        new_value=str(perf_settings.gpu_temp_warning_c),
                    )
                )

        return sorted(actions, key=lambda a: a.severity.value, reverse=True)

    # ── Model Offloading ──────────────────────────────────────────────

    async def unload_model(self, model_name: str) -> OptimizationAction:
        """Request Ollama to unload a model from GPU memory.

        Args:
            model_name: The Ollama model identifier to unload.

        Returns:
            OptimizationAction record of the operation.
        """
        client = await self._get_client()
        timestamp = __import__("datetime").datetime.utcnow()

        if perf_settings.dry_run:
            logger.info("[DRY-RUN] Would unload model: %s", model_name)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.OFFLOAD_LAYERS,
                severity=Severity.WARNING,
                target=model_name,
                description=f"Unload model {model_name} from GPU (dry-run)",
                success=True,
            )

        try:
            response = await client.post(
                "/api/generate",
                json={"model": model_name, "prompt": "", "keep_alive": 0},
            )
            response.raise_for_status()
            self._active_models.pop(model_name, None)
            logger.info("Unloaded model from GPU: %s", model_name)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.OFFLOAD_LAYERS,
                severity=Severity.WARNING,
                target=model_name,
                description=f"Unloaded model {model_name} from GPU",
                success=True,
            )
        except httpx.HTTPStatusError as exc:
            logger.error("Failed to unload model %s: HTTP %s", model_name, exc.response.status_code)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.OFFLOAD_LAYERS,
                severity=Severity.WARNING,
                target=model_name,
                description=f"Failed to unload model {model_name}",
                success=False,
                error_message=str(exc),
            )
        except Exception as exc:
            logger.error("Failed to unload model %s: %s", model_name, exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.OFFLOAD_LAYERS,
                severity=Severity.WARNING,
                target=model_name,
                description=f"Failed to unload model {model_name}",
                success=False,
                error_message=str(exc),
            )

    async def list_loaded_models(self) -> list[dict]:
        """Query Ollama for currently loaded models.

        Returns:
            List of model dictionaries from Ollama's API.
        """
        client = await self._get_client()
        try:
            response = await client.get("/api/ps")
            response.raise_for_status()
            data = response.json()
            return data.get("models", [])
        except Exception as exc:
            logger.warning("Failed to list loaded models: %s", exc)
            return []

    async def estimate_model_vram(self, model_name: str) -> int:
        """Estimate VRAM usage for a model by querying Ollama.

        Args:
            model_name: Ollama model identifier.

        Returns:
            Estimated VRAM in MB, or 0 if unknown.
        """
        loaded = await self.list_loaded_models()
        for model in loaded:
            if model.get("name") == model_name or model.get("model") == model_name:
                size_vram = model.get("size_vram", 0)
                # size_vram is in bytes
                return size_vram // (1024 * 1024) if size_vram else 0
        return 0

    # ── Allocation Planning ───────────────────────────────────────────

    async def plan_optimal_allocations(
        self, gpu_stats: list[GPUStats]
    ) -> list[ModelAllocation]:
        """Plan optimal model-to-GPU allocations given current state.

        Args:
            gpu_stats: Current GPU statistics.

        Returns:
            List of recommended model allocations.
        """
        allocations: list[ModelAllocation] = []
        if not gpu_stats:
            return allocations

        # Simple single-GPU strategy: all models to GPU 0
        # TODO: Multi-GPU tensor splitting for future hardware
        primary_gpu = gpu_stats[0]
        free_vram = primary_gpu.vram_free_mb

        loaded = await self.list_loaded_models()
        for model_info in loaded:
            name = model_info.get("name") or model_info.get("model", "unknown")
            vram_used = (model_info.get("size_vram", 0) or 0) // (1024 * 1024)

            # Determine if we should keep all layers on GPU
            if free_vram > perf_settings.model_offload_threshold_mb:
                gpu_layers = perf_settings.preferred_gpu_layers
            else:
                # Estimate: reduce layers to free up ~20% of model VRAM
                gpu_layers = max(1, int(perf_settings.preferred_gpu_layers * 0.6))
                if perf_settings.preferred_gpu_layers == -1:
                    # Auto mode: use half layers as conservative fallback
                    gpu_layers = -1  # Let Ollama decide

            allocations.append(
                ModelAllocation(
                    model_name=name,
                    gpu_layers=gpu_layers,
                    main_gpu=primary_gpu.gpu_index,
                    estimated_vram_mb=vram_used,
                )
            )

        return allocations
