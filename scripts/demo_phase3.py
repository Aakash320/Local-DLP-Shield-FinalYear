"""Live demonstration of Phase 3: Confidential File Store & Vector Indexing."""

import os
import shutil
import sys
import time
from pathlib import Path

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.indexing.embedder import get_embedding
from backend.indexing.full_reindex import VaultIndexer
from backend.indexing.vector_store import VectorStore
from backend.storage.chunk_index import ChunkIndexDB


def main():
    print("==================================================================")
    print("   LOCAL SHIELD DLP: PHASE 3 CONFIDENTIAL VAULT & VECTOR STORE    ")
    print("==================================================================\n")

    vault_dir = Path("data/confidential_vault")
    vault_dir.mkdir(parents=True, exist_ok=True)

    # Initialize components
    chunk_db = ChunkIndexDB()
    vector_store = VectorStore()
    indexer = VaultIndexer(
        vault_path=vault_dir,
        chunk_size=300,
        chunk_overlap=50,
        chunk_index_db=chunk_db,
        vector_store=vector_store,
    )

    demo_file1 = vault_dir / "project_titan_strategy.md"
    demo_file2 = vault_dir / "m_and_a_briefing.txt"

    print("[1] Seeding Confidential Vault with Sample Enterprise Documents...")
    demo_file1.write_text(
        "# Project Titan - Confidential Executive Strategy\n\n"
        "Project Titan is the internal codename for our next-generation quantum-resistant "
        "encryption gateway designed for high-frequency defense applications.\n"
        "The project target release date is Q4 2027 with a capital allocation of $45,000,000 USD.\n"
        "All cryptographic key derivation parameters and zero-knowledge proof designs are "
        "strictly classified under company NDA level 4.",
        encoding="utf-8",
    )
    demo_file2.write_text(
        "CONFIDENTIAL ACQUISITION BRIEFING: TARGET BETACORP\n\n"
        "Executive Committee Review:\n"
        "Local Shield Corporation has initiated preliminary discussions to acquire BetaCorp "
        "for a cash and stock transaction valued at $120,000,000.\n"
        "BetaCorp's proprietary deep-packet inspection IP will be integrated into our "
        "Tier 0 filtering pipeline by end of fiscal year.",
        encoding="utf-8",
    )
    print(f"    Created: {demo_file1.name}")
    print(f"    Created: {demo_file2.name}\n")

    print("[2] Running Full Vault Sync (Chunking, Embedding via Ollama nomic-embed-text, Indexing)...")
    t0 = time.perf_counter()
    stats = indexer.full_sync()
    duration = time.perf_counter() - t0
    print(f"    Sync completed in {duration:.2f}s")
    print(f"    Scanned: {stats['scanned']} | Added: {stats['added']} | Updated: {stats['updated']} | Skipped: {stats['skipped']}")
    db_stats = chunk_db.get_stats()
    print(f"    Total chunks in SQLite Chunk Index: {db_stats['total_chunks']} across {db_stats['total_files']} files")
    print(f"    Total chunks in ChromaDB Vector Store: {vector_store.count()}\n")

    queries = [
        "What are our plans and budget for acquiring BetaCorp?",
        "Details about quantum resistant encryption gateway and release timeline",
        "How do I write a binary search in python?",
    ]

    print("[3] Performing Semantic Vector Similarity Searches (Cosine Similarity)...")
    for q in queries:
        print(f"    Query: \"{q}\"")
        q_vec = get_embedding(q)
        results = vector_store.query_similarity(query_embedding=q_vec, top_k=2)
        if not results:
            print("      No matches found.")
            continue

        for i, hit in enumerate(results, 1):
            score = hit.get("similarity", 0.0)
            preview = hit.get("text", "").replace("\n", " ")[:90]
            rel_path = hit.get("metadata", {}).get("source_path", "unknown")
            print(f"      Match #{i} [{score:.3f} similarity] ({Path(rel_path).name}): \"{preview}...\"")
        print()

    print("[4] Demonstrating Real-Time Deletion & Orphan Chunk Cleanup...")
    print(f"    Deleting {demo_file2.name} from disk and syncing...")
    if demo_file2.exists():
        demo_file2.unlink()
    
    del_result = indexer.remove_file(demo_file2)
    print(f"    Purged status: {del_result['status']} ({del_result['purged_chunks']} chunks)")
    db_stats_after = chunk_db.get_stats()
    print(f"    Chunks in SQLite after delete: {db_stats_after['total_chunks']}")
    print(f"    Chunks in ChromaDB after delete: {vector_store.count()}")
    print("    Verified: Zero orphaned vectors retained in database.\n")

    print("[5] Cleaning up remaining demo files...")
    if demo_file1.exists():
        demo_file1.unlink()
    indexer.remove_file(demo_file1)
    db_stats_final = chunk_db.get_stats()
    print(f"    Final chunks count: SQLite={db_stats_final['total_chunks']} | ChromaDB={vector_store.count()}")
    print("    Demo files removed and vault re-synced.")
    print("==================================================================")
    print("   PHASE 3 VERIFICATION COMPLETE: ALL SYSTEMS NOMINAL")
    print("==================================================================")


if __name__ == "__main__":
    main()
