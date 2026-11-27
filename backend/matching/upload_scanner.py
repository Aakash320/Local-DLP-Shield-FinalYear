"""Upload interception and semantic candidate retrieval (Phase 4).

Extracts and chunks incoming file uploads, generates query embeddings, and searches
the ChromaDB confidential vector store for candidate source files above a similarity threshold.
Completely free of chat-model/LLM dependencies — runs in milliseconds on CPU/GPU.
"""

from dataclasses import dataclass, field
import io
import logging
from pathlib import Path
import re
from typing import Any

from backend.config import load_config
from backend.indexing.chunker import chunk_text
from backend.indexing.embedder import get_embeddings
from backend.indexing.vector_store import VectorStore

logger = logging.getLogger(__name__)

DEFAULT_SIMILARITY_THRESHOLD = 0.65
DEFAULT_MAX_FILE_SIZE_MB = 10.0
DEFAULT_TOP_K_CHUNKS = 3
DEFAULT_MAX_CANDIDATES = 5
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".py",
    ".js",
    ".ts",
    ".html",
    ".css",
    ".json",
    ".yaml",
    ".yml",
    ".csv",
    ".sql",
    ".sh",
    ".env",
    ".log",
    ".ini",
    ".conf",
}


@dataclass
class Candidate:
    """Represents a confidential reference document that matches an uploaded file."""

    source_path: str
    top_score: float
    matched_chunk_ids: list[str] = field(default_factory=list)
    matched_chunk_texts: list[str] = field(default_factory=list)
    query_chunk_indices: list[int] = field(default_factory=list)


def extract_text_from_bytes(file_bytes: bytes, filename: str) -> str:
    """Extract readable text from in-memory file bytes based on file extension."""
    suffix = Path(filename).suffix.lower()

    if suffix in TEXT_EXTENSIONS or not suffix:
        try:
            return file_bytes.decode("utf-8", errors="replace")
        except Exception:
            return ""

    if suffix == ".pdf":
        try:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(file_bytes))
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n\n".join(pages)
        except ImportError:
            ascii_strings = re.findall(rb"[\x20-\x7E\s]{4,}", file_bytes)
            return "\n".join(
                s.decode("latin-1", errors="ignore") for s in ascii_strings
            )
        except Exception as exc:
            logger.warning("PDF extraction failed for %s: %s", filename, exc)
            return ""

    # Check for binary file signatures (null bytes)
    if b"\x00" in file_bytes[:1024]:
        logger.debug("Skipping binary file upload with null bytes: %s", filename)
        return ""

    # Fallback to UTF-8 decoding with replacement
    try:
        return file_bytes.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _load_matching_config() -> tuple[float, float, int, int, int, int]:
    """Load matching configuration settings from config.yaml."""
    try:
        cfg = load_config()
        matching_cfg = cfg.get("matching", {})
        threshold = float(
            matching_cfg.get("similarity_threshold", DEFAULT_SIMILARITY_THRESHOLD)
        )
        max_size_mb = float(
            matching_cfg.get("max_file_size_mb", DEFAULT_MAX_FILE_SIZE_MB)
        )
        top_k = int(
            matching_cfg.get("top_k_chunks_per_query", DEFAULT_TOP_K_CHUNKS)
        )
        max_cand = int(
            matching_cfg.get("max_candidates", DEFAULT_MAX_CANDIDATES)
        )

        store_cfg = cfg.get("confidential_store", {})
        chunk_size = int(store_cfg.get("chunk_size", DEFAULT_CHUNK_SIZE))
        chunk_overlap = int(
            store_cfg.get("chunk_overlap", DEFAULT_CHUNK_OVERLAP)
        )

        return (
            threshold,
            max_size_mb,
            top_k,
            max_cand,
            chunk_size,
            chunk_overlap,
        )
    except Exception:
        return (
            DEFAULT_SIMILARITY_THRESHOLD,
            DEFAULT_MAX_FILE_SIZE_MB,
            DEFAULT_TOP_K_CHUNKS,
            DEFAULT_MAX_CANDIDATES,
            DEFAULT_CHUNK_SIZE,
            DEFAULT_CHUNK_OVERLAP,
        )


class UploadScanner:
    """Scans uploaded files against the indexed confidential vector store."""

    def __init__(
        self,
        vector_store: VectorStore | None = None,
        similarity_threshold: float | None = None,
        max_file_size_mb: float | None = None,
        top_k_chunks: int | None = None,
        max_candidates: int | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ):
        (
            cfg_thresh,
            cfg_size_mb,
            cfg_top_k,
            cfg_max_cand,
            cfg_chunk_size,
            cfg_overlap,
        ) = _load_matching_config()

        self.threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else cfg_thresh
        )
        self.max_file_size_mb = (
            max_file_size_mb if max_file_size_mb is not None else cfg_size_mb
        )
        self.top_k_chunks = (
            top_k_chunks if top_k_chunks is not None else cfg_top_k
        )
        self.max_candidates = (
            max_candidates if max_candidates is not None else cfg_max_cand
        )
        self.chunk_size = chunk_size or cfg_chunk_size
        self.chunk_overlap = chunk_overlap or cfg_overlap

        self.vector_store = vector_store or VectorStore()

    def find_candidates(
        self,
        file_bytes: bytes | None = None,
        filename: str = "upload.txt",
        file_path: Path | str | None = None,
    ) -> list[Candidate]:
        """Scan an uploaded file and retrieve candidate confidential reference documents.

        Returns empty list [] if:
        - File is empty, exceeds size cap, or has no extractable text.
        - Vector store has 0 indexed chunks.
        - No similarity matches exceed the threshold.
        """
        # 1. Resolve raw bytes
        if file_bytes is None:
            if file_path is None:
                return []
            p = Path(file_path)
            if not p.is_file():
                return []
            filename = p.name
            file_bytes = p.read_bytes()

        # 2. Check file size cap
        size_mb = len(file_bytes) / (1024 * 1024)
        if size_mb > self.max_file_size_mb:
            logger.warning(
                "Uploaded file %s (%.2f MB) exceeds max size limit of %.2f MB; skipping similarity search.",
                filename,
                size_mb,
                self.max_file_size_mb,
            )
            return []

        # 3. Check vector store state
        if self.vector_store.count() == 0:
            logger.debug(
                "Confidential vector store is empty; skipping similarity search."
            )
            return []

        # 4. Extract text
        text = extract_text_from_bytes(file_bytes, filename)
        if not text or not text.strip():
            return []

        # 5. Chunk text
        chunks = chunk_text(
            text,
            source_path=filename,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )
        if not chunks:
            return []

        # 6. Generate embeddings for uploaded chunks in batch
        chunk_texts = [c.text for c in chunks]
        try:
            embeddings = get_embeddings(chunk_texts)
        except Exception as exc:
            logger.error(
                "Failed to generate embeddings for upload chunks: %s", exc
            )
            return []

        if len(embeddings) != len(chunks):
            logger.error(
                "Embedding count (%d) mismatch chunk count (%d)",
                len(embeddings),
                len(chunks),
            )
            return []

        # 7. Query vector store per chunk & group by source document
        candidates_by_source: dict[str, dict[str, Any]] = {}

        for chunk_idx, emb in enumerate(embeddings):
            matches = self.vector_store.query_similarity(
                query_embedding=emb,
                top_k=self.top_k_chunks,
                threshold=self.threshold,
            )

            for hit in matches:
                sim = hit.get("similarity", 0.0)
                cid = hit.get("chunk_id", "")
                text_snippet = hit.get("text", "")
                metadata = hit.get("metadata", {})
                source_path = metadata.get("source_path", "unknown")

                if source_path not in candidates_by_source:
                    candidates_by_source[source_path] = {
                        "source_path": source_path,
                        "top_score": sim,
                        "chunk_ids": [],
                        "chunk_texts": [],
                        "query_chunk_indices": [],
                    }

                entry = candidates_by_source[source_path]
                if sim > entry["top_score"]:
                    entry["top_score"] = sim

                if cid and cid not in entry["chunk_ids"]:
                    entry["chunk_ids"].append(cid)
                    entry["chunk_texts"].append(text_snippet)

                if chunk_idx not in entry["query_chunk_indices"]:
                    entry["query_chunk_indices"].append(chunk_idx)

        if not candidates_by_source:
            return []

        # 8. Transform into Candidate dataclasses & sort by top_score descending
        candidates = [
            Candidate(
                source_path=entry["source_path"],
                top_score=round(entry["top_score"], 4),
                matched_chunk_ids=entry["chunk_ids"],
                matched_chunk_texts=entry["chunk_texts"],
                query_chunk_indices=entry["query_chunk_indices"],
            )
            for entry in candidates_by_source.values()
        ]

        candidates.sort(key=lambda c: c.top_score, reverse=True)
        return candidates[: self.max_candidates]


def find_candidates(
    file_bytes: bytes | None = None,
    filename: str = "upload.txt",
    file_path: Path | str | None = None,
    vector_store: VectorStore | None = None,
    similarity_threshold: float | None = None,
) -> list[Candidate]:
    """Functional wrapper for finding candidate confidential reference documents."""
    scanner = UploadScanner(
        vector_store=vector_store,
        similarity_threshold=similarity_threshold,
    )
    return scanner.find_candidates(
        file_bytes=file_bytes, filename=filename, file_path=file_path
    )
