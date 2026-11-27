"""SQLite metadata and mapping store for indexed confidential files.

Ensures exact bidirectional tracking between filesystem files and ChromaDB vectors.
Guarantees zero orphaned vectors when files are edited, moved, or deleted.
"""

from pathlib import Path
import sqlite3
import time

DEFAULT_DB_PATH = "data/chunk_index.sqlite3"


class ChunkIndexDB:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS files (
                    source_path TEXT PRIMARY KEY,
                    file_hash TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    source_path TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content_hash TEXT NOT NULL,
                    FOREIGN KEY (source_path) REFERENCES files(source_path) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source_path);
                """
            )

    def get_file_hash(self, source_path: str) -> str | None:
        """Return the recorded SHA-256 hash for a source file, or None if not indexed."""
        with self._get_connection() as conn:
            cur = conn.execute(
                "SELECT file_hash FROM files WHERE source_path = ?",
                (source_path,),
            )
            row = cur.fetchone()
            return row[0] if row else None

    def get_chunk_ids_for_file(self, source_path: str) -> list[str]:
        """Return all chunk IDs currently mapped to this file."""
        with self._get_connection() as conn:
            cur = conn.execute(
                "SELECT chunk_id FROM chunks WHERE source_path = ? ORDER BY chunk_index ASC",
                (source_path,),
            )
            return [row[0] for row in cur.fetchall()]

    def record_file_chunks(
        self,
        source_path: str,
        file_hash: str,
        chunk_records: list[tuple[str, int, str]],
    ) -> list[str]:
        """Atomically record file chunks in SQLite.

        chunk_records: list of (chunk_id, chunk_index, content_hash)
        Returns the list of old chunk IDs that were replaced (to be removed from ChromaDB).
        """
        old_chunk_ids: list[str] = []
        with self._get_connection() as conn:
            # 1. Fetch old chunk IDs to return for vector cleanup
            cur = conn.execute(
                "SELECT chunk_id FROM chunks WHERE source_path = ?",
                (source_path,),
            )
            old_chunk_ids = [row[0] for row in cur.fetchall()]

            # 2. Clear old chunk rows for this file
            conn.execute(
                "DELETE FROM chunks WHERE source_path = ?", (source_path,)
            )

            # 3. Insert or update the files entry
            now = time.time()
            conn.execute(
                """
                INSERT INTO files (source_path, file_hash, chunk_count, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_path) DO UPDATE SET
                    file_hash = excluded.file_hash,
                    chunk_count = excluded.chunk_count,
                    updated_at = excluded.updated_at
                """,
                (source_path, file_hash, len(chunk_records), now),
            )

            # 4. Insert all new chunk records
            conn.executemany(
                """
                INSERT OR REPLACE INTO chunks (chunk_id, source_path, chunk_index, content_hash)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (cid, source_path, idx, chash)
                    for (cid, idx, chash) in chunk_records
                ],
            )

        return old_chunk_ids

    def remove_file(self, source_path: str) -> list[str]:
        """Remove a file from the index. Returns list of removed chunk IDs for vector cleanup."""
        old_chunk_ids: list[str] = []
        with self._get_connection() as conn:
            cur = conn.execute(
                "SELECT chunk_id FROM chunks WHERE source_path = ?",
                (source_path,),
            )
            old_chunk_ids = [row[0] for row in cur.fetchall()]
            conn.execute(
                "DELETE FROM files WHERE source_path = ?", (source_path,)
            )
        return old_chunk_ids

    def get_all_indexed_paths(self) -> dict[str, str]:
        """Return dict of {source_path: file_hash} for all indexed files."""
        with self._get_connection() as conn:
            cur = conn.execute("SELECT source_path, file_hash FROM files")
            return {row[0]: row[1] for row in cur.fetchall()}

    def get_stats(self) -> dict:
        """Return index statistics."""
        with self._get_connection() as conn:
            total_files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[
                0
            ]
            total_chunks = conn.execute(
                "SELECT COUNT(*) FROM chunks"
            ).fetchone()[0]
            return {
                "total_files": total_files,
                "total_chunks": total_chunks,
                "db_path": str(self.db_path),
            }
