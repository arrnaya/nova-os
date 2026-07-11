"""ChromaDB vector memory for semantic search."""

import logging
from pathlib import Path
from typing import Dict, List

import chromadb
from chromadb.config import Settings as ChromaSettings
import httpx

from ..config import settings

logger = logging.getLogger("nova_core.memory")


class VectorMemory:
    """ChromaDB-backed semantic memory store.

    Stores interactions, documents, and web pages as embeddings for
    semantic retrieval using nomic-embed-text via Ollama.
    """

    PERSIST_DIR = Path.home() / ".nova" / "vectors"
    EMBEDDING_MODEL = "nomic-embed-text"

    def __init__(self) -> None:
        self.PERSIST_DIR.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(self.PERSIST_DIR),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self.interactions = self.client.get_or_create_collection("interactions")
        self.documents = self.client.get_or_create_collection("documents")
        self.web_pages = self.client.get_or_create_collection("web_pages")

    async def embed(self, text: str) -> List[float]:
        """Generate an embedding using nomic-embed-text via Ollama.

        Args:
            text: Text to embed.

        Returns:
            Embedding vector as a list of floats.
        """
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{settings.ollama_host}/api/embeddings",
                json={"model": self.EMBEDDING_MODEL, "prompt": text},
                timeout=30.0,
            )
            data = response.json()
            return data.get("embedding", [])

    async def store_interaction(self, intent: str, response: str, interaction_id: str) -> None:
        """Store an interaction in the vector memory.

        Args:
            intent: User intent text.
            response: NOVA response text.
            interaction_id: Unique identifier for the interaction.
        """
        combined = f"User: {intent}\nNOVA: {response}"
        embedding = await self.embed(combined)
        if not embedding:
            logger.warning("Failed to generate embedding for interaction")
            return

        self.interactions.add(
            embeddings=[embedding],
            documents=[combined],
            ids=[interaction_id or f"interaction_{hash(combined) & 0xFFFFFFFF}"],
            metadatas=[{"intent": intent, "type": "interaction"}],
        )

    async def search(self, query: str, collection: str = "interactions", n: int = 5) -> List[Dict]:
        """Semantic search across stored memories.

        Args:
            query: Query text to search for.
            collection: Collection name to search (interactions, documents, web_pages).
            n: Number of results to return.

        Returns:
            List of result dictionaries with document, metadata, and distance.
        """
        embedding = await self.embed(query)
        if not embedding:
            return []

        col = getattr(self, collection, self.interactions)

        try:
            count = col.count()
            results = col.query(
                query_embeddings=[embedding],
                n_results=min(n, max(count, 1)),
            )
        except Exception as exc:
            logger.error("Vector search failed: %s", exc)
            return []

        if not results["documents"] or not results["documents"][0]:
            return []

        return [
            {
                "document": doc,
                "metadata": meta,
                "distance": dist,
            }
            for doc, meta, dist in zip(
                results["documents"][0],
                results["metadatas"][0],
                results["distances"][0],
            )
        ]

    async def store_document(self, path: str, content: str) -> None:
        """Store a document for semantic retrieval.

        Args:
            path: File path of the document.
            content: Full text content of the document.
        """
        chunks = self._chunk_text(content)
        embeddings = []
        for chunk in chunks:
            emb = await self.embed(chunk)
            if emb:
                embeddings.append(emb)

        if not embeddings:
            return

        self.documents.add(
            embeddings=embeddings,
            documents=chunks,
            ids=[f"{Path(path).name}_{i}" for i in range(len(chunks))],
            metadatas=[{"path": path, "chunk": i} for i in range(len(chunks))],
        )

    def _chunk_text(self, text: str, chunk_size: int = 512) -> List[str]:
        """Split text into overlapping chunks for storage.

        Args:
            text: Text to chunk.
            chunk_size: Number of words per chunk.

        Returns:
            List of text chunks.
        """
        words = text.split()
        chunks = []
        for i in range(0, len(words), chunk_size - 64):
            chunk = " ".join(words[i : i + chunk_size])
            chunks.append(chunk)
        return chunks if chunks else [text]
