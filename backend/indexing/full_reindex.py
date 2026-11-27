"""Startup and on-demand synchronization engine for the confidential vault.

Walks the designated confidential folder, detects additions/modifications/deletions
via SHA-256 content hashing, and synchronizes both ChromaDB and SQLite index.
"""

import logging
from pathlib import Path
from typing import Any

from backend.config import load_config
from backend.storage.chunk_index import ChunkIndexDB
from .chunker import chunk_file, compute_file_hash
from .embedder import get_embeddings
from .vector_store import VectorStore

logger = logging.getLogger(__name__)

DEFAULT_VAULT_FOLDER = "data/confidential_vault"
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100

SUPPORTED_EXTENSIONS = {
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
    ".pdf",
}


def _get_vault_config() -> tuple[str, int, int]:
    try:
        cfg = load_config()
        store_cfg = cfg.get("confidential_store", {})
        folder = store_cfg.get("folder_path", DEFAULT_VAULT_FOLDER)
        chunk_size = store_cfg.get("chunk_size", DEFAULT_CHUNK_SIZE)
        chunk_overlap = store_cfg.get("chunk_overlap", DEFAULT_CHUNK_OVERLAP)
        return folder, chunk_size, chunk_overlap
    except Exception:
        return DEFAULT_VAULT_FOLDER, DEFAULT_CHUNK_SIZE, DEFAULT_CHUNK_OVERLAP


class VaultIndexer:
    """Coordinates full sync and atomic updates for confidential documents."""

    def __init__(
        self,
        vault_path: str | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        chunk_index_db: ChunkIndexDB | None = None,
        vector_store: VectorStore | None = None,
    ):
        cfg_folder, cfg_size, cfg_overlap = _get_vault_config()
        self.vault_path = Path(vault_path or cfg_folder)
        self.chunk_size = chunk_size or cfg_size
        self.chunk_overlap = chunk_overlap or cfg_overlap

        self.vault_path.mkdir(parents=True, exist_ok=True)
        self.index_db = chunk_index_db or ChunkIndexDB()
        self.vector_store = vector_store or VectorStore()

    def sync_file(self, file_path: Path | str) -> dict[str, Any]:
        """Index a single file (create or update).

        Returns status dict: {'status': 'added'|'updated'|'skipped'|'empty', 'chunks': int}
        """
        path = Path(file_path).resolve()
        if not path.is_file():
            return {"status": "missing", "chunks": 0}

        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return {"status": "unsupported", "chunks": 0}

        current_hash = compute_file_hash(path)
        recorded_hash = self.index_db.get_file_hash(str(path))

        # 1. Skip if completely unchanged
        if recorded_hash == current_hash:
            return {"status": "skipped", "chunks": 0}

        # 2. Extract and chunk
        _, chunks = chunk_file(
            path,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )

        if not chunks:
            # File is empty or produced no textual chunks
            old_cids = self.index_db.remove_file(str(path))
            self.vector_store.delete_chunks(old_cids)
            return {"status": "empty", "chunks": 0}

        # 3. Embed chunks in batches
        texts = [c.text for c in chunks]
        embeddings = get_embeddings(texts)

        # 4. Atomic SQLite update (returns old chunk IDs)
        chunk_records = [
            (c.chunk_id, c.chunk_index, c.content_hash) for c in chunks
        ]
        old_chunk_ids = self.index_db.record_file_chunks(
            source_path=str(path),
            file_hash=current_hash,
            chunk_records=chunk_records,
        )

        # 5. ChromaDB vector sync (purge old, upsert new)
        if old_chunk_ids:
            self.vector_store.delete_chunks(old_chunk_ids)
        self.vector_store.upsert_chunks(chunks, embeddings)

        action = "updated" if recorded_hash else "added"
        logger.info("Successfully %s file: %s (%d chunks)", action, path.name, len(chunks))
        return {"status": action, "chunks": len(chunks)}

    def remove_file(self, file_path: Path | str) -> dict[str, Any]:
        """Remove a file from both SQLite and ChromaDB."""
        path = Path(file_path).resolve()
        old_cids = self.index_db.remove_file(str(path))
        if old_cids:
            self.vector_store.delete_chunks(old_cids)
            logger.info("Purged %d chunks for deleted file: %s", len(old_cids), path.name)
            return {"status": "deleted", "purged_chunks": len(old_cids)}
        return {"status": "not_indexed", "purged_chunks": 0}

    def full_sync(self) -> dict[str, Any]:
        """Walk the vault folder and bring the vector index into 100% synchronization."""
        self.vault_path.mkdir(parents=True, exist_ok=True)
        stats = {
            "scanned": 0,
            "added": 0,
            "updated": 0,
            "deleted": 0,
            "skipped": 0,
            "total_chunks": 0,
        }

        # 1. Discover all current files on disk
        current_disk_paths: set[str] = set()
        for p in self.vault_path.rglob("*"):
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
                current_disk_paths.add(str(p.resolve()))

        # 2. Check each disk file
        for file_path_str in current_disk_paths:
            stats["scanned"] += 1
            res = self.sync_file(file_path_str)
            action = res.get("status")
            if action in stats:
                stats[action] += 1
            stats["total_chunks"] += res.get("chunks", 0)

        # 3. Detect deleted files (present in SQLite but missing from disk)
        all_indexed = self.index_db.get_all_indexed_paths()
        for indexed_path in all_indexed:
            if indexed_path not in current_disk_paths:
                del_res = self.remove_file(indexed_path)
                if del_res.get("status") == "deleted":
                    stats["deleted"] += 1

        stats["total_chunks"] = self.vector_store.count()
        return stats
