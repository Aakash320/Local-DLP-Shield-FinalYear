"""Unit tests for upload interception and candidate similarity search (Phase 4)."""

from pathlib import Path
from unittest.mock import patch

import pytest

from backend.indexing.chunker import Chunk
from backend.indexing.vector_store import VectorStore
from backend.matching.upload_scanner import (
    Candidate,
    UploadScanner,
    extract_text_from_bytes,
    find_candidates,
)


def _mock_embeddings(texts: list[str], **kwargs) -> list[list[float]]:
    """Generate deterministic 4D embeddings based on text markers."""
    res = []
    for t in texts:
        if "titan" in t.lower() or "secret" in t.lower():
            res.append([1.0, 0.0, 0.0, 0.0])
        elif "cookie" in t.lower() or "recipe" in t.lower():
            res.append([0.0, 1.0, 0.0, 0.0])
        else:
            res.append([0.0, 0.0, 1.0, 0.0])
    return res


def test_extract_text_from_bytes():
    # Plain text
    txt_bytes = b"Hello, this is a plain text file."
    assert extract_text_from_bytes(txt_bytes, "test.txt") == "Hello, this is a plain text file."

    # Markdown
    md_bytes = b"# Heading\nSome content."
    assert "Heading" in extract_text_from_bytes(md_bytes, "doc.md")

    # Binary with null bytes -> returns empty
    bin_bytes = b"\x00\x01\x02\x03\x00ELFbinarydata"
    assert extract_text_from_bytes(bin_bytes, "program.bin") == ""


def test_empty_or_oversized_file(tmp_path: Path):
    store = VectorStore(db_path=str(tmp_path / "chroma"), collection_name="test_empty")
    scanner = UploadScanner(vector_store=store, max_file_size_mb=0.001)  # ~1 KB cap

    # Empty file
    assert scanner.find_candidates(file_bytes=b"", filename="empty.txt") == []
    assert scanner.find_candidates(file_bytes=b"   \n\t  ", filename="blank.txt") == []

    # Oversized file
    big_bytes = b"A" * 2000  # 2 KB > 1 KB cap
    assert scanner.find_candidates(file_bytes=big_bytes, filename="big.txt") == []


def test_empty_vector_store(tmp_path: Path):
    store = VectorStore(db_path=str(tmp_path / "chroma"), collection_name="test_zero")
    assert store.count() == 0
    res = find_candidates(file_bytes=b"Some confidential leak", filename="leak.txt", vector_store=store)
    assert res == []


def test_find_candidates_matching_and_grouping(tmp_path: Path):
    store = VectorStore(db_path=str(tmp_path / "chroma"), collection_name="test_matching")

    # Seed vector store with 2 confidential documents
    ref_chunks = [
        Chunk(
            chunk_id="ref_titan_1",
            text="Project Titan confidential quantum cryptographic specs Part 1",
            source_path="/vault/titan_plan.md",
            chunk_index=0,
            content_hash="h1",
        ),
        Chunk(
            chunk_id="ref_titan_2",
            text="Project Titan secret defense budget allocation $45M Part 2",
            source_path="/vault/titan_plan.md",
            chunk_index=1,
            content_hash="h2",
        ),
        Chunk(
            chunk_id="ref_cookie",
            text="Grandma chocolate chip cookie secret recipe with vanilla",
            source_path="/vault/cookies.txt",
            chunk_index=0,
            content_hash="h3",
        ),
    ]
    ref_embeddings = [
        [1.0, 0.0, 0.0, 0.0],  # Titan 1
        [1.0, 0.0, 0.0, 0.0],  # Titan 2
        [0.0, 1.0, 0.0, 0.0],  # Cookie
    ]
    store.upsert_chunks(ref_chunks, ref_embeddings)
    assert store.count() == 3

    scanner = UploadScanner(
        vector_store=store,
        similarity_threshold=0.70,
        chunk_size=100,
        chunk_overlap=20,
    )

    upload_content = b"Leaked notes: This covers the Project Titan secret deployment details."

    with patch("backend.matching.upload_scanner.get_embeddings", side_effect=_mock_embeddings):
        candidates = scanner.find_candidates(
            file_bytes=upload_content,
            filename="leak_notes.txt",
        )

    assert len(candidates) == 1
    top_cand = candidates[0]
    assert isinstance(top_cand, Candidate)
    assert top_cand.source_path == "/vault/titan_plan.md"
    assert top_cand.top_score >= 0.99
    # Grouped both Titan chunks
    assert "ref_titan_1" in top_cand.matched_chunk_ids
    assert "ref_titan_2" in top_cand.matched_chunk_ids
    assert len(top_cand.matched_chunk_texts) == 2


def test_find_candidates_threshold_clean_miss(tmp_path: Path):
    store = VectorStore(db_path=str(tmp_path / "chroma"), collection_name="test_miss")

    # Seed confidential chunk
    ref_chunks = [
        Chunk(
            chunk_id="ref_titan",
            text="Project Titan secret defense specs",
            source_path="/vault/titan.md",
            chunk_index=0,
            content_hash="h1",
        ),
    ]
    store.upsert_chunks(ref_chunks, [[1.0, 0.0, 0.0, 0.0]])

    scanner = UploadScanner(
        vector_store=store,
        similarity_threshold=0.80,
    )

    # Benign unrelated upload (maps to [0, 0, 1, 0], orthogonal to [1, 0, 0, 0])
    benign_content = b"General greeting: Hello team, hope you are having a nice day."

    with patch("backend.matching.upload_scanner.get_embeddings", side_effect=_mock_embeddings):
        candidates = scanner.find_candidates(
            file_bytes=benign_content,
            filename="greeting.txt",
        )

    # Cosine similarity is 0.0 < 0.80 -> empty list (fast path)
    assert candidates == []


def test_find_candidates_from_file_path(tmp_path: Path):
    store = VectorStore(db_path=str(tmp_path / "chroma"), collection_name="test_filepath")
    store.upsert_chunks(
        [Chunk("c1", "Titan secret", "/vault/titan.md", 0, "h1")],
        [[1.0, 0.0, 0.0, 0.0]],
    )

    upload_file = tmp_path / "upload_memo.txt"
    upload_file.write_text("Project Titan leaked data", encoding="utf-8")

    scanner = UploadScanner(vector_store=store, similarity_threshold=0.5)

    with patch("backend.matching.upload_scanner.get_embeddings", side_effect=_mock_embeddings):
        candidates = scanner.find_candidates(file_path=upload_file)

    assert len(candidates) == 1
    assert candidates[0].source_path == "/vault/titan.md"


@pytest.mark.llm
def test_upload_scanner_live_ollama(tmp_path: Path):
    """Live test using Ollama nomic-embed-text embedding model."""
    from backend.indexing.embedder import get_embedding

    store = VectorStore(
        db_path=str(tmp_path / "chroma_live"),
        collection_name="test_live_matching",
    )

    # 1. Index confidential reference file
    ref_text = (
        "CONFIDENTIAL M&A STRATEGY: Target acquisition of AlphaCorp for $85,000,000 USD. "
        "Strict non-disclosure agreements apply to all board members."
    )
    ref_emb = get_embedding(ref_text)
    store.upsert_chunks(
        [Chunk("chunk_alpha", ref_text, "/vault/alpha_acquisition.txt", 0, "hash_alpha")],
        [ref_emb],
    )
    assert store.count() == 1

    scanner = UploadScanner(
        vector_store=store,
        similarity_threshold=0.65,
    )

    # 2. Upload closely matching excerpt (semantic leak)
    leak_bytes = b"Executive briefing on purchasing AlphaCorp for eighty five million dollars under NDA."
    candidates = scanner.find_candidates(
        file_bytes=leak_bytes,
        filename="leak.txt",
    )
    assert len(candidates) >= 1
    assert candidates[0].source_path == "/vault/alpha_acquisition.txt"
    assert candidates[0].top_score >= 0.65

    # 3. Upload completely unrelated code snippet (clean miss)
    code_bytes = b"def binary_search(arr, target):\n    low, high = 0, len(arr)-1\n    return -1"
    benign_cands = scanner.find_candidates(
        file_bytes=code_bytes,
        filename="search.py",
    )
    assert benign_cands == []
