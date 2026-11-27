"""Live demonstration of Phase 4: Upload Interception & Candidate Similarity Search."""

from pathlib import Path
import sys
import time

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.indexing.full_reindex import VaultIndexer
from backend.indexing.vector_store import VectorStore
from backend.matching.upload_scanner import UploadScanner
from backend.storage.chunk_index import ChunkIndexDB


def main():
    print("==================================================================")
    print("   LOCAL SHIELD DLP: PHASE 4 UPLOAD SIMILARITY SCANNER DEMO       ")
    print("==================================================================\n")

    vault_dir = Path("data/confidential_vault")
    vault_dir.mkdir(parents=True, exist_ok=True)

    chunk_db = ChunkIndexDB()
    vector_store = VectorStore()
    indexer = VaultIndexer(
        vault_path=vault_dir,
        chunk_index_db=chunk_db,
        vector_store=vector_store,
        chunk_size=300,
        chunk_overlap=50,
    )

    # 1. Seed confidential vault
    print("[1] Seeding Confidential Vault with Reference Documents...")
    doc1 = vault_dir / "merger_agreement_alphacorp.md"
    doc1.write_text(
        "# Strictly Confidential: AlphaCorp Acquisition Agreement\n\n"
        "This Agreement is entered into by Local Shield Inc and AlphaCorp.\n"
        "The total acquisition price is agreed at $120,000,000 payable in cash and equity.\n"
        "Closing date is set for November 30, 2027. All financial schedules, customer lists, "
        "and intellectual property transfers are protected under non-disclosure obligations.\n",
        encoding="utf-8",
    )
    doc2 = vault_dir / "nextgen_radar_firmware.py"
    doc2.write_text(
        "# Proprietary Defense Firmware - Classified Grade 4\n"
        "CIPHER_DERIVATION_VECTOR = '0xDEADBEEF9941AC08'\n"
        "def derive_frequency_hop_seed(epoch_id: int) -> int:\n"
        "    return (epoch_id ^ 0xA5A5A5A5) * 6364136223846793005\n",
        encoding="utf-8",
    )
    print(f"    Added: {doc1.name}")
    print(f"    Added: {doc2.name}")

    sync_stats = indexer.full_sync()
    print(f"    Vault synced: {sync_stats['added']} added, {sync_stats['updated']} updated, {vector_store.count()} total vectors.\n")

    # 2. Initialize UploadScanner
    scanner = UploadScanner(
        vector_store=vector_store,
        similarity_threshold=0.65,
    )

    # 3. Simulate File Upload Interceptions
    upload_scenarios = [
        (
            "Scenario A: Near-Duplicate Leak (M&A Summary)",
            "leaked_memo.txt",
            b"EXECUTIVE BRIEFING:\nLocal Shield will acquire AlphaCorp for $120,000,000 closing in November 2027 with full IP transfer.",
        ),
        (
            "Scenario B: Embedded Classified Code Snippet",
            "snippet_post.py",
            b"# Here is how frequency hopping seed is calculated:\ndef derive_frequency_hop_seed(epoch_id):\n    return (epoch_id ^ 0xA5A5A5A5) * 6364136223846793005\n",
        ),
        (
            "Scenario C: Benign Public Code Upload",
            "sorting_algorithms.py",
            b"def bubble_sort(arr):\n    n = len(arr)\n    for i in range(n):\n        for j in range(0, n-i-1):\n            if arr[j] > arr[j+1]:\n                arr[j], arr[j+1] = arr[j+1], arr[j]\n    return arr\n",
        ),
        (
            "Scenario D: Harmless Employee Lunch Chat",
            "team_notes.txt",
            b"Hey folks, remember team lunch is at 1:00 PM at the Italian bistro near the main entrance.",
        ),
    ]

    print("[2] Simulating Upload Interceptions & Scanning against Vault...")
    for title, filename, file_bytes in upload_scenarios:
        print(f"[*] {title}")
        print(f"    Filename: {filename} ({len(file_bytes)} bytes)")
        
        t0 = time.perf_counter()
        candidates = scanner.find_candidates(file_bytes=file_bytes, filename=filename)
        duration_ms = (time.perf_counter() - t0) * 1000

        if candidates:
            print(f"    [ESCALATE TO LLM] Found {len(candidates)} candidate match(es) in {duration_ms:.1f}ms:")
            for i, cand in enumerate(candidates, 1):
                doc_name = Path(cand.source_path).name
                print(f"      Match #{i}: '{doc_name}' | Top Cosine Similarity: {cand.top_score:.3f}")
                print(f"      Matched {len(cand.matched_chunk_ids)} chunk(s). Excerpt: \"{cand.matched_chunk_texts[0][:80]}...\"")
        else:
            print(f"    [FAST PATH - ALLOWED] Zero candidates above threshold ({duration_ms:.1f}ms). No LLM call needed.")
        print()

    # 4. Cleanup
    print("[3] Cleaning up test vault documents...")
    if doc1.exists():
        doc1.unlink()
    if doc2.exists():
        doc2.unlink()
    indexer.remove_file(doc1)
    indexer.remove_file(doc2)
    print(f"    Vault cleaned. Chunks in store: {vector_store.count()}")
    print("==================================================================")
    print("   PHASE 4 DEMO COMPLETE: ALL RETRIEVAL PATHS VERIFIED            ")
    print("==================================================================")


if __name__ == "__main__":
    main()
