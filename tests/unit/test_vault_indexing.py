"""Integration and lifecycle tests for vault indexing and file watching (Phase 3)."""

from pathlib import Path
import time
from unittest.mock import patch

from backend.indexing.full_reindex import VaultIndexer
from backend.indexing.vector_store import VectorStore
from backend.indexing.watcher import VaultWatcher
from backend.storage.chunk_index import ChunkIndexDB


def _fake_embeddings(texts: list[str], **kwargs) -> list[list[float]]:
    # Deterministic dummy 4D embedding based on length
    return [[float(len(t) % 10), 0.5, 0.2, 0.1] for t in texts]


def test_vault_indexer_full_lifecycle(tmp_path: Path):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    db_file = tmp_path / "chunks.sqlite3"
    chroma_dir = tmp_path / "chroma"

    index_db = ChunkIndexDB(str(db_file))
    vector_store = VectorStore(
        db_path=str(chroma_dir), collection_name="test_vault"
    )

    indexer = VaultIndexer(
        vault_path=str(vault_dir),
        chunk_size=100,
        chunk_overlap=20,
        chunk_index_db=index_db,
        vector_store=vector_store,
    )

    with patch(
        "backend.indexing.full_reindex.get_embeddings",
        side_effect=_fake_embeddings,
    ):
        # 1. Add file
        doc1 = vault_dir / "confidential_plan.txt"
        doc1.write_text(
            "Top secret business plan: Project Falcon will expand into Europe.",
            encoding="utf-8",
        )

        res1 = indexer.sync_file(doc1)
        assert res1["status"] == "added"
        assert res1["chunks"] >= 1
        assert vector_store.count() >= 1

        # 2. Re-sync without changes -> skipped
        res_skip = indexer.sync_file(doc1)
        assert res_skip["status"] == "skipped"

        # 3. Modify file -> updated (old chunks deleted, new chunks inserted)
        doc1.write_text(
            "Revised secret plan: Project Falcon expands to Asia and Europe with new partners.",
            encoding="utf-8",
        )
        res_upd = indexer.sync_file(doc1)
        assert res_upd["status"] == "updated"

        # 4. Add second file and run full_sync
        doc2 = vault_dir / "audit.md"
        doc2.write_text("# Internal Financial Audit 2026\nConfidential records.\n", encoding="utf-8")
        sync_stats = indexer.full_sync()
        assert sync_stats["scanned"] == 2
        assert sync_stats["added"] == 1
        assert sync_stats["skipped"] == 1

        # 5. Delete file from disk and full_sync -> purged
        doc1.unlink()
        sync_stats2 = indexer.full_sync()
        assert sync_stats2["deleted"] == 1
        assert index_db.get_file_hash(str(doc1.resolve())) is None


def test_vault_watcher_lifecycle(tmp_path: Path):
    vault_dir = tmp_path / "watch_vault"
    vault_dir.mkdir()

    events_fired = []

    def on_event(action, path):
        events_fired.append((action, path))

    index_db = ChunkIndexDB(str(tmp_path / "watch_chunks.sqlite3"))
    vector_store = VectorStore(
        db_path=str(tmp_path / "watch_chroma"), collection_name="test_watch_vault"
    )
    indexer = VaultIndexer(
        vault_path=str(vault_dir),
        chunk_index_db=index_db,
        vector_store=vector_store,
    )

    watcher = VaultWatcher(
        vault_path=vault_dir,
        indexer=indexer,
        on_event_callback=on_event,
    )

    assert not watcher.is_running
    watcher.start()
    assert watcher.is_running

    # Trigger creation
    test_file = vault_dir / "memo.txt"
    with patch(
        "backend.indexing.full_reindex.get_embeddings",
        side_effect=_fake_embeddings,
    ):
        test_file.write_text("Hello watcher secret", encoding="utf-8")
        time.sleep(1.0)  # Wait for debounced watchdog event

    watcher.stop()
    assert not watcher.is_running
    assert len(events_fired) >= 1
    assert any(e[0] in ("created", "modified") for e in events_fired)
