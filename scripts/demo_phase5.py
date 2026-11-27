"""Live demonstration of Phase 5: Semantic Verification via Local LLM."""

from pathlib import Path
import sys
import time

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.indexing.full_reindex import VaultIndexer
from backend.indexing.vector_store import VectorStore
from backend.matching.llm_verifier import scan_and_verify
from backend.matching.upload_scanner import UploadScanner
from backend.storage.chunk_index import ChunkIndexDB


def main():
    print("==================================================================")
    print("   LOCAL SHIELD DLP: PHASE 5 SEMANTIC VERIFICATION DEMO (LLM)     ")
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
    print("[1] Seeding Confidential Vault with Reference M&A Agreement...")
    ref_doc = vault_dir / "alphacorp_m_and_a.md"
    ref_doc.write_text(
        "# Strictly Confidential: AlphaCorp Acquisition Agreement\n\n"
        "This Agreement is entered into between Local Shield Corp and AlphaCorp.\n"
        "The total acquisition price is fixed at $120,000,000 payable in cash and equity.\n"
        "Target closing date is November 30, 2027. All cryptographic intellectual property "
        "and patent portfolios shall transfer to buyer under non-disclosure obligations.\n",
        encoding="utf-8",
    )
    print(f"    Added: {ref_doc.name}")
    sync_stats = indexer.full_sync()
    print(f"    Vault synced: {sync_stats['added']} added, {vector_store.count()} chunks in vector store.\n")

    scanner = UploadScanner(vector_store=vector_store, similarity_threshold=0.65)

    # 2. Test scenarios
    scenarios = [
        (
            "Scenario 1: Rephrased Confidential Leak (Substantive Match)",
            "leaked_memo.txt",
            b"Executive Memo: We have agreed to acquire AlphaCorp for one hundred and twenty million dollars "
            b"with target closing in late 2027. Patent and crypto IP transfer is included.",
            "Expected: Phase 4 Match -> Phase 5 LLM confirms is_match=True -> BLOCKED",
        ),
        (
            "Scenario 2: Shared Legal Boilerplate (Crucial Negative Case)",
            "standard_vendor_agreement.txt",
            b"# Standard Mutual Non-Disclosure Agreement\n"
            b"This Agreement is entered into by the parties under non-disclosure obligations.\n"
            b"All disclosures made shall be held in strict confidence and governed by applicable state law.\n"
            b"Neither party shall disclose confidential terms to any third party without written consent.",
            "Expected: Phase 4 Match (boilerplate) -> Phase 5 LLM rejects is_match=False -> ALLOWED",
        ),
        (
            "Scenario 3: Completely Unrelated File (Fast Path)",
            "quicksort.py",
            b"def quick_sort(arr):\n    if len(arr) <= 1: return arr\n    pivot = arr[len(arr) // 2]\n"
            b"    return quick_sort([x for x in arr if x < pivot]) + [x for x in arr if x == pivot] + quick_sort([x for x in arr if x > pivot])\n",
            "Expected: Phase 4 Zero Candidates -> Fast Path (Zero LLM calls) -> ALLOWED",
        ),
    ]

    print("[2] Running End-to-End Scan & Semantic Verification (scan_and_verify)...")
    for title, filename, file_bytes, expectation in scenarios:
        print(f"[*] {title}")
        print(f"    Target: {filename} ({len(file_bytes)} bytes)")
        print(f"    {expectation}")

        t0 = time.perf_counter()
        result = scan_and_verify(
            file_bytes=file_bytes,
            filename=filename,
            scanner=scanner,
        )
        duration_ms = (time.perf_counter() - t0) * 1000

        print(f"    [Result in {duration_ms:.1f}ms]:")
        status = "[BLOCKED - LEAK CONFIRMED]" if result.matched else "[ALLOWED - SAFE]"
        print(f"      Verdict:          {status}")
        print(f"      Similarity Score: {result.similarity_score:.3f}")
        print(f"      Matched File:     {Path(result.matched_source_path).name if result.matched_source_path else 'None'}")
        print(f"      LLM Verdict:      {result.llm_verdict}")
        print(f"      Reason:           {result.llm_reason}")
        print()

    # 3. Cleanup
    print("[3] Cleaning up test vault documents...")
    if ref_doc.exists():
        ref_doc.unlink()
    indexer.remove_file(ref_doc)
    print(f"    Vault cleaned. Vectors in store: {vector_store.count()}")
    print("==================================================================")
    print("   PHASE 5 DEMO COMPLETE: SEMANTIC VERIFICATION FULLY OPERATIONAL ")
    print("==================================================================")


if __name__ == "__main__":
    main()
