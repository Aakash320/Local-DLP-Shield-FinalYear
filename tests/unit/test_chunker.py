"""Unit tests for document chunker and hashing (Phase 3)."""

from pathlib import Path
from backend.indexing.chunker import chunk_file, chunk_text, compute_file_hash


def test_chunk_text_basic():
    sample = "Hello world! This is a test sentence for chunking."
    chunks = chunk_text(sample, source_path="dummy.txt", chunk_size=20, chunk_overlap=5)

    assert len(chunks) > 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].source_path == "dummy.txt"
    assert len(chunks[0].chunk_id) > 0
    assert len(chunks[0].content_hash) == 64


def test_chunk_text_empty_and_whitespace():
    assert chunk_text("", source_path="empty.txt") == []
    assert chunk_text("   \n\t  ", source_path="spaces.txt") == []


def test_chunk_file_txt(tmp_path: Path):
    file = tmp_path / "secret.txt"
    content = "Project Falcon confidential roadmap:\n1. Launch prototype\n2. Secure patents\n"
    file.write_text(content, encoding="utf-8")

    fhash, chunks = chunk_file(file, chunk_size=30, chunk_overlap=10)
    assert len(fhash) == 64
    assert len(chunks) >= 2
    assert fhash == compute_file_hash(file)
    assert all(c.source_path == str(file.resolve()) for c in chunks)


def test_chunk_file_code(tmp_path: Path):
    file = tmp_path / "algo.py"
    file.write_text("def encrypt(key, data):\n    return data ^ key\n", encoding="utf-8")

    fhash, chunks = chunk_file(file)
    assert len(fhash) == 64
    assert len(chunks) == 1
    assert "encrypt" in chunks[0].text
