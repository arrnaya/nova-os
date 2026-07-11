"""Ollama client — async interface for local LLMs."""

import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from ..config import settings

logger = logging.getLogger("nova_core.models")


class OllamaClient:
    """Async client for Ollama API.

    Supports text generation, chat completion, streaming chat, and
    embedding generation for local models running on Ollama.
    """

    def __init__(self, base_url: Optional[str] = None) -> None:
        self.base_url = base_url or settings.ollama_host

    async def generate(
        self,
        model: str,
        prompt: str,
        images: Optional[List[str]] = None,
        stream: bool = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generate text from a prompt using a local model.

        Args:
            model: Ollama model name.
            prompt: Text prompt.
            images: Optional base64-encoded images for vision models.
            stream: Whether to stream the response.
            options: Additional generation options (temperature, etc.).

        Returns:
            Ollama API response dictionary.
        """
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": stream,
        }
        if images:
            payload["images"] = images
        if options:
            payload["options"] = options

        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    async def chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        stream: bool = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Chat completion using a local model.

        Args:
            model: Ollama model name.
            messages: List of message dicts with 'role' and 'content' keys.
            stream: Whether to stream the response.
            options: Additional generation options.

        Returns:
            Ollama API response dictionary.
        """
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
        }
        if options:
            payload["options"] = options

        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.base_url}/api/chat",
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    async def stream_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        options: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[str, None]:
        """Stream chat tokens from a local model.

        Args:
            model: Ollama model name.
            messages: List of message dicts.
            options: Additional generation options.

        Yields:
            Token strings as they are generated.
        """
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        if options:
            payload["options"] = options

        async with httpx.AsyncClient(timeout=120.0) as client:
            async with client.stream(
                "POST", f"{self.base_url}/api/chat", json=payload
            ) as response:
                async for line in response.aiter_lines():
                    if line:
                        try:
                            data = json.loads(line)
                            content = data.get("message", {}).get("content", "")
                            if content:
                                yield content
                        except json.JSONDecodeError:
                            continue

    async def embeddings(self, model: str, prompt: str) -> List[float]:
        """Generate embeddings from a local model.

        Args:
            model: Ollama embedding model name.
            prompt: Text to embed.

        Returns:
            Embedding vector as a list of floats.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{self.base_url}/api/embeddings",
                json={"model": model, "prompt": prompt},
            )
            response.raise_for_status()
            data = response.json()
            return data.get("embedding", [])

    async def list_models(self) -> List[str]:
        """List available models on the Ollama server.

        Returns:
            List of model names.
        """
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
            data = response.json()
            return [m.get("name", "") for m in data.get("models", [])]
