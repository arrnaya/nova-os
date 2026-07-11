"""nomic-embed-text wrapper via Ollama."""

from typing import List

import httpx

from ..config import settings


class Embedder:
    """Wrapper for nomic-embed-text via Ollama.

    Provides a simple async interface for generating text embeddings
    that are used by the vector memory store.
    """

    MODEL = "nomic-embed-text"

    async def embed(self, text: str) -> List[float]:
        """Generate an embedding for a single text string.

        Args:
            text: Input text to embed.

        Returns:
            Embedding vector as a list of floats.
        """
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{settings.ollama_host}/api/embeddings",
                json={"model": self.MODEL, "prompt": text},
                timeout=30.0,
            )
            data = response.json()
            return data.get("embedding", [])

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for a batch of texts.

        Args:
            texts: List of input texts.

        Returns:
            List of embedding vectors.
        """
        results = []
        for text in texts:
            emb = await self.embed(text)
            results.append(emb)
        return results
