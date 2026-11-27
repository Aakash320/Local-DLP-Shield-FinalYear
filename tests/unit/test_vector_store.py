"""Unit tests for ChromaDB Vector Store integration (Phase 3)."""

from pathlib import Path
from backend.indexing.chunker import Chunk
from backend.indexing.vector_store import VectorStore


def test_vector_store_upsert_query_delete(tmp_path: Path):
    store = VectorStore(
        db_path=str(tmp_path / "chroma"),
        collection_name="test_collection",
    )

    chunks = [
        Chunk("id1", "Alpha text content", "file1.txt", 0, "hash1"),
        Chunk("id2", "Beta text content", "file1.txt", 1, "hash2"),
        Chunk("id3", "Gamma text content", "file2.txt", 0, "hash3"),
    ]
    # Synthetic orthogonal 4D embeddings
    embeddings = [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
    ]

    store.upsert_chunks(chunks, embeddings)
    assert store.count() == 3

    # Query with identical vector to id1
    matches = store.query_similarity([1.0, 0.0, 0.0, 0.0], top_k=2)
    assert len(matches) == 2
    assert matches[0]["chunk_id"] == "id1"
    assert matches[0]["similarity"] >= 0.99
    assert matches[0]["metadata"]["source_path"] == "file1.txt"

    # Query with threshold
    high_matches = store.query_similarity(
        [1.0, 0.0, 0.0, 0.0], top_k=5, threshold=0.9
    )
    assert len(high_matches) == 1
    assert high_matches[0]["chunk_id"] == "id1"

    # Delete chunk
    store.delete_chunks(["id1"])
    assert store.count() == 2
    remaining = store.query_similarity([1.0, 0.0, 0.0, 0.0], top_k=5)
    assert not any(m["chunk_id"] == "id1" for m in remaining)
