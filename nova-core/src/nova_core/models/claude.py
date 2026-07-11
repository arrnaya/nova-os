"""Anthropic Claude API client — async interface for cloud LLM."""

import logging
from typing import Dict, List, Optional

import httpx

from ..config import settings

logger = logging.getLogger("nova_core.models")


class ClaudeClient:
    """Async client for Anthropic Claude API.

    Provides chat completion for complex reasoning tasks that benefit
    from cloud model capabilities when the user has explicitly enabled
    cloud processing and provided an API key.
    """

    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self.api_key = api_key or settings.anthropic_api_key
        self.model = settings.cloud_model or "claude-sonnet-4-6"

    async def chat(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        temperature: float = 0.3,
        system: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send a chat request to the Claude API.

        Args:
            messages: List of message dicts with 'role' and 'content' keys.
            max_tokens: Maximum tokens to generate.
            temperature: Sampling temperature.
            system: Optional system prompt.

        Returns:
            Anthropic API response dictionary.

        Raises:
            RuntimeError: If the API key is not configured.
        """
        if not self.api_key:
            raise RuntimeError("Anthropic API key not configured")

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
        }
        if system:
            payload["system"] = system

        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                self.API_URL,
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    async def complete(self, prompt: str, max_tokens: int = 4096) -> str:
        """Simple completion helper.

        Args:
            prompt: User prompt.
            max_tokens: Maximum tokens to generate.

        Returns:
            Generated text string.
        """
        result = await self.chat(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
        )
        content = result.get("content", [])
        if content and isinstance(content, list):
            return content[0].get("text", "")
        return str(content)
