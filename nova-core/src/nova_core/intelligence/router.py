"""Model router — decides which model to use based on task complexity."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class ModelTier(Enum):
    """Model tier enum representing different capability/latency trade-offs."""

    INSTANT = "instant"  # Llama 3.2 3B — <100ms, simple tasks
    LOCAL = "local"      # Llama 3.3 70B — best local quality
    CODE = "code"        # Qwen2.5-Coder — code tasks
    VISION = "vision"    # LLaVA — screen understanding
    CLOUD = "cloud"      # Claude API — complex reasoning


@dataclass
class RoutingDecision:
    """Result of a model routing decision."""

    tier: ModelTier
    model: str
    reasoning: str
    estimated_latency_ms: int


class ModelRouter:
    """Routes tasks to the appropriate model based on complexity and type."""

    ROUTING_RULES = {
        "code": ModelTier.CODE,
        "debug": ModelTier.CODE,
        "script": ModelTier.CODE,
        "analyze": ModelTier.CLOUD,
        "research": ModelTier.CLOUD,
        "draft": ModelTier.LOCAL,
        "summarize": ModelTier.LOCAL,
        "remind": ModelTier.INSTANT,
        "open": ModelTier.INSTANT,
        "close": ModelTier.INSTANT,
        "volume": ModelTier.INSTANT,
        "brightness": ModelTier.INSTANT,
    }

    MODEL_MAP = {
        ModelTier.INSTANT: "llama3.2:3b-instruct-q8_0",
        ModelTier.LOCAL: "nova-brain",
        ModelTier.CODE: "qwen2.5-coder:32b-instruct-q4_K_M",
        ModelTier.VISION: "llava:34b-v1.6-q4_K_M",
        ModelTier.CLOUD: "claude-sonnet-4-6",
    }

    def route(self, intent: str, has_internet: bool = True) -> RoutingDecision:
        """Route a user intent to the best model tier.

        Args:
            intent: Natural language user intent.
            has_internet: Whether the system has internet connectivity.

        Returns:
            RoutingDecision with chosen tier, model name, and estimated latency.
        """
        intent_lower = intent.lower()

        for keyword, tier in self.ROUTING_RULES.items():
            if keyword in intent_lower:
                if tier == ModelTier.CLOUD and not has_internet:
                    tier = ModelTier.LOCAL
                return RoutingDecision(
                    tier=tier,
                    model=self.MODEL_MAP[tier],
                    reasoning=f"Keyword match: '{keyword}'",
                    estimated_latency_ms=self._estimate_latency(tier),
                )

        return RoutingDecision(
            tier=ModelTier.LOCAL,
            model=self.MODEL_MAP[ModelTier.LOCAL],
            reasoning="Default routing",
            estimated_latency_ms=self._estimate_latency(ModelTier.LOCAL),
        )

    def _estimate_latency(self, tier: ModelTier) -> int:
        latency_map = {
            ModelTier.INSTANT: 100,
            ModelTier.LOCAL: 800,
            ModelTier.CODE: 1200,
            ModelTier.VISION: 2000,
            ModelTier.CLOUD: 3000,
        }
        return latency_map[tier]
