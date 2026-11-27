"""ChromaDB Vector Store integration for confidential document chunks.

Manages persistent on-disk vector storage, chunk upserts, deletion, and cosine similarity querying.
Uses manual vector insertion to avoid default Chroma embedding model downloads.
"""

from typing import Any
import chromadb

from backend.config import load_config
from .chunker import Chunk

DEFAULT_CHROMA_PATH = "data/chroma"
DEFAULT_COLLECTION_NAME = "confidential_chunks"


class VectorStore:
    def __init__(
        self,
        db_path: str | None = None,
        collection_name: str | None = None,
    ):
        cfg = self._load_store_config()
        self.db_path = db_path or cfg.get("path", DEFAULT_CHROMA_PATH)
        self.collection_name = collection_name or cfg.get(
            "collection", DEFAULT_COLLECTION_NAME
        )

        # Initialize persistent on-disk client
        self.client = chromadb.PersistentClient(path=str(self.db_path))

        # Cosine distance space: distance = 1 - cosine_similarity
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,  # Explicitly None to prevent silent HuggingFace downloads
        )

    def _load_store_config(self) -> dict[str, Any]:
        try:
            cfg = load_config()
            return cfg.get("vector_db", {})
        except Exception:
            return {}

    def upsert_chunks(
        self,
        chunks: list[Chunk],
        embeddings: list[list[float]],
    ) -> None:
        """Upsert document chunks and their pre-computed embeddings into ChromaDB."""
        if not chunks:
            return

        if len(chunks) != len(embeddings):
            raise ValueError(
                f"Mismatch: {len(chunks)} chunks provided with {len(embeddings)} embeddings."
            )

        ids = [c.chunk_id for c in chunks]
        documents = [c.text for c in chunks]
        metadatas = [
            {
                "source_path": c.source_path,
                "chunk_index": c.chunk_index,
                "content_hash": c.content_hash,
            }
            for c in chunks
        ]

        self.collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def delete_chunks(self, chunk_ids: list[str]) -> None:
        """Remove chunks from ChromaDB by their IDs."""
        if not chunk_ids:
            return
        self.collection.delete(ids=chunk_ids)

    def query_similarity(
        self,
        query_embedding: list[float],
        top_k: int = 5,
        threshold: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Query top-k most similar chunks for a given query embedding vector.

        Returns list of match dictionaries sorted by highest similarity score (1.0 = identical).
        """
        count = self.collection.count()
        if count == 0:
            return []

        n_results = min(top_k, count)
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"],
        )

        matches: list[dict[str, Any]] = []
        if not results or not results.get("ids"):
            return matches

        ids = results["ids"][0]
        distances = (
            results.get("distances", [[]])[0] if results.get("distances") else []
        )
        documents = (
            results.get("documents", [[]])[0] if results.get("documents") else []
        )
        metadatas = (
            results.get("metadatas", [[]])[0] if results.get("metadatas") else []
        )

        for i in range(len(ids)):
            dist = distances[i] if i < len(distances) else 1.0
            # Cosine distance in Chroma HNSW: sim = 1.0 - distance
            similarity = max(0.0, 1.0 - dist)
            if similarity < threshold:
                continue

            matches.append(
                {
                    "chunk_id": ids[i],
                    "similarity": round(similarity, 4),
                    "distance": round(dist, 4),
                    "text": documents[i] if i < len(documents) else "",
                    "metadata": metadatas[i] if i < len(metadatas) else {},
                }
            )

        return sorted(matches, key=lambda m: m["similarity"], reverse=True)

    def count(self) -> int:
        """Return total number of vectors stored in the collection."""
        return self.collection.count()

    def reset(self) -> None:
        """Clear all vectors from the collection."""
        self.client.delete_collection(self.collection_name)
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,
        )
