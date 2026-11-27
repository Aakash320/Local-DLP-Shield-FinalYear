"""Unit tests for SQLite chunk index mapping store (Phase 3)."""

from pathlib import Path
from backend.storage.chunk_index import ChunkIndexDB


def test_chunk_index_lifecycle(tmp_path: Path):
    db_file = tmp_path / "test_chunks.sqlite3"
    idx = ChunkIndexDB(str(db_file))

    # Initial state
    assert idx.get_file_hash("doc1.txt") is None
    assert idx.get_chunk_ids_for_file("doc1.txt") == []

    # Insert 3 chunks
    chunks_v1 = [("c1", 0, "hash1"), ("c2", 1, "hash2"), ("c3", 2, "hash3")]
    old_cids = idx.record_file_chunks("doc1.txt", "filehash_v1", chunks_v1)
    assert old_cids == []
    assert idx.get_file_hash("doc1.txt") == "filehash_v1"
    assert idx.get_chunk_ids_for_file("doc1.txt") == ["c1", "c2", "c3"]

    # Update file: now only 2 chunks (c4, c5)
    chunks_v2 = [("c4", 0, "hash4"), ("c5", 1, "hash5")]
    old_cids = idx.record_file_chunks("doc1.txt", "filehash_v2", chunks_v2)
    assert set(old_cids) == {"c1", "c2", "c3"}  # Cleans up old vectors
    assert idx.get_file_hash("doc1.txt") == "filehash_v2"
    assert idx.get_chunk_ids_for_file("doc1.txt") == ["c4", "c5"]

    # Delete file
    deleted_cids = idx.remove_file("doc1.txt")
    assert set(deleted_cids) == {"c4", "c5"}
    assert idx.get_file_hash("doc1.txt") is None
    assert idx.get_chunk_ids_for_file("doc1.txt") == []


def test_chunk_index_all_paths_and_stats(tmp_path: Path):
    db_file = tmp_path / "test_stats.sqlite3"
    idx = ChunkIndexDB(str(db_file))

    idx.record_file_chunks("a.txt", "hash_a", [("ca1", 0, "h1")])
    idx.record_file_chunks("b.txt", "hash_b", [("cb1", 0, "h2"), ("cb2", 1, "h3")])

    paths = idx.get_all_indexed_paths()
    assert paths == {"a.txt": "hash_a", "b.txt": "hash_b"}

    stats = idx.get_stats()
    assert stats["total_files"] == 2
    assert stats["total_chunks"] == 3
