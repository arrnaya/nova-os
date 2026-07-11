"""Vision analysis module for NOVA OS.

Uses LLaVA (Large Language and Vision Assistant) via Ollama to
describe screen content and answer questions about what's visible.
"""

import base64
import json
from pathlib import Path
from typing import Optional

import httpx


class VisionAnalyzer:
    """Analyzes screenshots using LLaVA vision model via Ollama API.

    Provides natural language descriptions of screen content,
    plus targeted Q&A about specific UI elements or text visible.
    """

    VISION_MODEL = "llava:34b-v1.6-q4_K_M"
    OLLAMA_HOST = "http://localhost:11434"
    DEFAULT_TIMEOUT = 30.0

    # Prompt templates for different analysis modes
    DESCRIBE_PROMPT = (
        "Describe what is on this computer screen in 2-3 sentences. "
        "Focus on: what application is open, what content is visible, "
        "what the user appears to be doing. Be specific and factual."
    )

    READ_PROMPT = (
        "Read and transcribe all visible text on this screen. "
        "Preserve layout and structure as much as possible. "
        "Include window titles, menu items, and any code or documents visible."
    )

    QUESTION_PROMPT_TEMPLATE = (
        "Look at this computer screen and answer the following question. "
        "Be concise and factual.\n\nQuestion: {question}"
    )

    def __init__(
        self,
        ollama_host: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the vision analyzer.

        Args:
            ollama_host: URL of the Ollama server. Defaults to localhost.
            model: Name of the LLaVA model to use. Defaults to llava:34b-v1.6-q4_K_M.
            timeout: Request timeout in seconds.
        """
        self.ollama_host = ollama_host or self.OLLAMA_HOST
        self.model = model or self.VISION_MODEL
        self.timeout = timeout

    async def describe(self, image_path: Path) -> str:
        """Generate a natural language description of the screen content.

        Args:
            image_path: Path to the screenshot image.

        Returns:
            Description string from the vision model.
        """
        return await self._analyze(image_path, self.DESCRIBE_PROMPT)

    async def read_text(self, image_path: Path) -> str:
        """Extract all visible text from the screen.

        Args:
            image_path: Path to the screenshot image.

        Returns:
            Transcribed text from the vision model.
        """
        return await self._analyze(image_path, self.READ_PROMPT)

    async def ask(self, image_path: Path, question: str) -> str:
        """Ask a specific question about the screen content.

        Args:
            image_path: Path to the screenshot image.
            question: Natural language question about what's visible.

        Returns:
            Answer string from the vision model.
        """
        prompt = self.QUESTION_PROMPT_TEMPLATE.format(question=question)
        return await self._analyze(image_path, prompt)

    async def _analyze(self, image_path: Path, prompt: str) -> str:
        """Send image and prompt to LLaVA via Ollama API.

        Args:
            image_path: Path to the screenshot image.
            prompt: Text prompt to send with the image.

        Returns:
            Model response text.

        Raises:
            RuntimeError: If the Ollama API request fails.
        """
        image_b64 = _encode_image(image_path)

        url = f"{self.ollama_host}/api/generate"
        payload = {
            "model": self.model,
            "prompt": prompt,
            "images": [image_b64],
            "stream": False,
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
                return data.get("response", "").strip()
            except httpx.HTTPStatusError as e:
                raise RuntimeError(
                    f"Ollama vision API returned error {e.response.status_code}: "
                    f"{e.response.text}"
                ) from e
            except httpx.ConnectError as e:
                raise RuntimeError(
                    f"Cannot connect to Ollama at {self.ollama_host}. "
                    "Ensure Ollama is running and the vision model is pulled."
                ) from e
            except Exception as e:
                raise RuntimeError(
                    f"Unexpected error during vision analysis: {e}"
                ) from e

    async def health_check(self) -> dict:
        """Check if Ollama and the vision model are available.

        Returns:
            Dict with status information.
        """
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.ollama_host}/api/tags")
                response.raise_for_status()
                data = response.json()
                models = [m.get("name", "") for m in data.get("models", [])]
                available = any(self.model in m or m in self.model for m in models)
                return {
                    "status": "ok" if available else "model_missing",
                    "ollama_host": self.ollama_host,
                    "vision_model": self.model,
                    "available_models": models,
                }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "ollama_host": self.ollama_host,
                "vision_model": self.model,
            }


def _encode_image(image_path: Path) -> str:
    """Base64-encode an image file for API transmission.

    Args:
        image_path: Path to the image file.

    Returns:
        Base64-encoded string of the image.
    """
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode()


class MockVisionAnalyzer:
    """Mock vision analyzer for testing without Ollama.

    Returns predefined responses based on prompt type.
    """

    def __init__(self) -> None:
        """Initialize the mock analyzer."""
        self.call_count = 0

    async def describe(self, image_path: Path) -> str:
        """Return a mock description."""
        self.call_count += 1
        return f"Mock description of {image_path.name} (call #{self.call_count})"

    async def read_text(self, image_path: Path) -> str:
        """Return mock text extraction."""
        return "Mock extracted text from screen."

    async def ask(self, image_path: Path, question: str) -> str:
        """Return a mock answer."""
        return f"Mock answer to: {question}"

    async def health_check(self) -> dict:
        """Return mock health status."""
        return {"status": "mock", "vision_model": "mock"}

    async def _analyze(self, image_path: Path, prompt: str) -> str:
        """Return a generic mock response."""
        return "Mock vision analysis response."
