"""Document parsing and sliding-window chunker for confidential files.

Splits diverse document types (txt, md, code, pdf) into overlapping chunks.
Produces structured Chunk objects with deterministic IDs and content hashes.
"""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100


@dataclass(frozen=True)
class Chunk:
    """An immutable, structured chunk of a confidential document."""

    chunk_id: str  # Deterministic unique ID: {file_hash[:12]}_{chunk_index}
    text: str  # Original chunk text snippet
    source_path: str  # Normalized relative or absolute source file path
    chunk_index: int  # 0-indexed position within document
    content_hash: str  # SHA-256 hex digest of the chunk's text


def compute_file_hash(file_path: Path | str) -> str:
    """Compute the SHA-256 hash of a file on disk."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while block := f.read(65536):
            hasher.update(block)
    return hasher.hexdigest()


def extract_text_from_file(file_path: Path | str) -> str:
    """Extract plain text from supported document types."""
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix in {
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
    }:
        return path.read_text(encoding="utf-8", errors="replace")

    if suffix == ".pdf":
        try:
            import pypdf

            reader = pypdf.PdfReader(str(path))
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n\n".join(pages)
        except ImportError:
            # Fallback if pypdf not installed: try binary-safe text extraction of ASCII strings
            content = path.read_bytes()
            ascii_strings = re.findall(rb"[\x20-\x7E\s]{4,}", content)
            return "\n".join(
                s.decode("latin-1", errors="ignore") for s in ascii_strings
            )
        except Exception:
            return ""

    # Fallback for generic text files
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def chunk_text(
    text: str,
    source_path: str,
    file_hash: str | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Chunk]:
    """Split text into overlapping sliding-window chunks.

    Guarantees that empty or whitespace-only chunks are discarded.
    """
    clean_text = text.strip()
    if not clean_text:
        return []

    prefix = (file_hash or hashlib.sha256(text.encode("utf-8")).hexdigest())[
        :12
    ]
    step = max(1, chunk_size - chunk_overlap)
    chunks: list[Chunk] = []
    chunk_index = 0

    for start in range(0, len(clean_text), step):
        end = min(start + chunk_size, len(clean_text))
        snippet = clean_text[start:end].strip()
        if not snippet:
            continue

        chunk_hash = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
        path_hash = hashlib.sha256(source_path.encode("utf-8")).hexdigest()[:8]
        chunk_id = f"{prefix}_{path_hash}_{chunk_index:04d}_{chunk_hash[:8]}"

        chunks.append(
            Chunk(
                chunk_id=chunk_id,
                text=snippet,
                source_path=source_path,
                chunk_index=chunk_index,
                content_hash=chunk_hash,
            )
        )
        chunk_index += 1

        if end >= len(clean_text):
            break

    return chunks


def chunk_file(
    file_path: Path | str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> tuple[str, list[Chunk]]:
    """Extract text and generate chunks from a document on disk.

    Returns (file_hash, list[Chunk]).
    """
    path = Path(file_path)
    file_hash = compute_file_hash(path)
    text = extract_text_from_file(path)
    chunks = chunk_text(
        text=text,
        source_path=str(path.resolve()),
        file_hash=file_hash,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    return file_hash, chunks
