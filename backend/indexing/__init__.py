"""Indexing package for Local Shield DLP."""

from .chunker import Chunk, chunk_file, chunk_text, compute_file_hash
from .embedder import EmbedderError, get_embedding, get_embeddings
from .full_reindex import VaultIndexer
from .vector_store import VectorStore
from .watcher import VaultWatcher

__all__ = [
    "Chunk",
    "chunk_file",
    "chunk_text",
    "compute_file_hash",
    "get_embedding",
    "get_embeddings",
    "EmbedderError",
    "VectorStore",
    "VaultIndexer",
    "VaultWatcher",
]
