"""Unified Interactive Demonstration Runner for Local Shield DLP (Phases 1 - 6).

Consolidates all phase-specific demonstration flows and the live stream presenter
into a single, unified command-line tool.

Usage:
  python scripts/demo.py                 # Interactive selection menu
  python scripts/demo.py --phase 1       # Run Phase 1: Deterministic Detection (Tier 0/1)
  python scripts/demo.py --phase 2       # Run Phase 2: Local LLM Text Classifier (Tier 2)
  python scripts/demo.py --phase 3       # Run Phase 3: Confidential Vault & Vector Indexing
  python scripts/demo.py --phase 4       # Run Phase 4: Upload Candidate Similarity Search
  python scripts/demo.py --phase 5       # Run Phase 5: Semantic Verification via Local LLM
  python scripts/demo.py --phase 6       # Run Phase 6: Multi-Signal Risk Fusion Engine
  python scripts/demo.py --stream        # Run Phase 6 Live Telemetry Stream (1000 events)
  python scripts/demo.py --stream-fast   # Stream run without delay (benchmark)
  python scripts/demo.py --stream-leaks  # Stream run displaying only flagged leaks
"""

import argparse
from pathlib import Path
import sys
import time

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.detection.fusion import fuse, should_escalate_tier2
from backend.detection.llm_detector import LLMVerdict, classify
from backend.detection.models import Detection
from backend.detection.tiers import run_tier0, run_tier1
from backend.indexing.full_reindex import VaultIndexer
from backend.indexing.vector_store import VectorStore
from backend.matching.llm_verifier import VectorMatchResult, scan_and_verify
from backend.matching.upload_scanner import UploadScanner
from backend.storage.chunk_index import ChunkIndexDB

# Terminal formatting
CLR_RESET = "\033[0m"
CLR_RED   = "\033[91;1m"
CLR_ORANGE= "\033[38;5;208;1m"
CLR_YELLOW= "\033[93;1m"
CLR_BLUE  = "\033[94m"
CLR_GREEN = "\033[92m"
CLR_GRAY  = "\033[90m"
CLR_CYAN  = "\033[96;1m"


def print_banner(text: str) -> None:
    print(f"\n{'=' * 75}\n  {CLR_CYAN}{text}{CLR_RESET}\n{'=' * 75}")


# -------------------------------------------------------------------------
# Phase 1: Deterministic Detection (Tier 0 & Tier 1)
# -------------------------------------------------------------------------
def run_phase1_demo() -> None:
    print_banner("PHASE 1: DETERMINISTIC DETECTION LAYER (TIER 0 & TIER 1)")
    test_samples = {
        "Valid Visa Card": "Processing payment for card 4111 1111 1111 1111 on file.",
        "Aadhaar Number": "Resident UID verification: 2345 6789 0124.",
        "PAN Card": "Income tax PAN provided is ABCPE1234F.",
        "AWS Access Key": "Deploy key: AKIAIOSFODNN7EXAMPLE.",
        "DB Connection URI": "postgres://admin:s3cretPass@db.internal:5432/production",
        "High-Entropy Secret": "API_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        "Confidential Memo": "NOTICE: This document is CONFIDENTIAL and proprietary.",
        "Email & Phone": "Please reach out to priya@example.com or call +91 98765 43210.",
        "Harmless Text": "Team sync meeting scheduled for 3:00 PM in Conference Room B.",
    }
    for label, sample in test_samples.items():
        t0 = run_tier0(sample)
        t1 = run_tier1(sample)
        print(f"[*] Scenario: {label}")
        print(f"    Text: \"{sample}\"")
        if t0:
            hits = [f"{d.detector} (category={d.category}, conf={d.confidence})" for d in t0]
            print(f"    {CLR_RED}--> Tier 0 Hit [High Certainty]:{CLR_RESET} {hits}")
        if t1:
            hits = [f"{d.detector} (category={d.category}, conf={d.confidence})" for d in t1]
            print(f"    {CLR_YELLOW}--> Tier 1 Hit [Heuristic]:{CLR_RESET}      {hits}")
        if not t0 and not t1:
            print(f"    {CLR_GREEN}--> Result: [CLEAN] (No sensitive patterns fired){CLR_RESET}")
        print()


# -------------------------------------------------------------------------
# Phase 2: Local LLM Classifier (Tier 2)
# -------------------------------------------------------------------------
def run_phase2_demo() -> None:
    print_banner("PHASE 2: LOCAL LLM TEXT CLASSIFIER (TIER 2)")
    samples = [
        (
            "Confidential Strategy",
            "Project Falcon Q3 internal financial forecast: operating revenue expected to grow 45%. Do not share outside executive team.",
        ),
        (
            "Internal Credentials & Tokens",
            "Here is the temporary auth token for production cluster: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.prod_9941",
        ),
        (
            "Employee Salary Data",
            "CONFIDENTIAL HR Records: Priya Sharma - Senior Engineer - Base salary: 28,00,000 INR per annum.",
        ),
        (
            "Benign Conversation",
            "Hey everyone, don't forget the team lunch at 12:30 PM in the cafeteria today!",
        ),
        (
            "Benign Public Code",
            "def quick_sort(arr):\n    if len(arr) <= 1: return arr\n    return quick_sort([x for x in arr[1:] if x < arr[0]]) + [arr[0]] + quick_sort([x for x in arr[1:] if x >= arr[0]])",
        ),
    ]
    for title, text in samples:
        print(f"[*] Scenario: {title}")
        print(f"    Snippet: \"{text[:80]}{'...' if len(text) > 80 else ''}\"")
        t0 = run_tier0(text)
        t1 = run_tier1(text)
        if t0:
            print(f"    [Tier 0 Hits]: {[d.detector for d in t0]}")
        if t1:
            print(f"    [Tier 1 Hits]: {[d.detector for d in t1]}")

        start = time.perf_counter()
        verdict = classify(text)
        latency = time.perf_counter() - start

        status = f"{CLR_RED}[BLOCKED / SENSITIVE]{CLR_RESET}" if verdict.is_sensitive else f"{CLR_GREEN}[ALLOWED / BENIGN]{CLR_RESET}"
        print(f"    [Tier 2 LLM]: {status}")
        print(f"      Category:   {verdict.category}")
        print(f"      Confidence: {verdict.confidence:.2f}")
        print(f"      Reason:     {verdict.reason}")
        print(f"      Latency:    {latency:.2f}s\n")


# -------------------------------------------------------------------------
# Phase 3: Confidential Vault & Vector Indexing
# -------------------------------------------------------------------------
def run_phase3_demo() -> None:
    print_banner("PHASE 3: CONFIDENTIAL VAULT & VECTOR STORE INDEXING")
    vault_dir = Path("data/confidential_vault")
    vault_dir.mkdir(parents=True, exist_ok=True)

    chunk_db = ChunkIndexDB()
    vector_store = VectorStore()
    indexer = VaultIndexer(
        vault_path=vault_dir,
        chunk_size=300,
        chunk_overlap=50,
        chunk_index_db=chunk_db,
        vector_store=vector_store,
    )

    doc1 = vault_dir / "project_titan_strategy.md"
    doc2 = vault_dir / "m_and_a_briefing.txt"
    doc1.write_text(
        "# Project Titan - Confidential Executive Strategy\n\n"
        "Project Titan is the internal codename for our next-generation quantum-resistant encryption gateway.\n"
        "Target release date Q4 2027 with capital allocation of $45,000,000 USD. Strictly NDA Level 4.",
        encoding="utf-8",
    )
    doc2.write_text(
        "CONFIDENTIAL ACQUISITION BRIEFING: TARGET BETACORP\n\n"
        "Discussions initiated to acquire BetaCorp for $120,000,000 in cash and stock.",
        encoding="utf-8",
    )
    print(f"[*] Seeded reference files:\n    - {doc1.name}\n    - {doc2.name}")
    stats = indexer.full_sync()
    print(f"    Vector Index Sync: {stats['added']} added, {stats['updated']} updated, {vector_store.count()} chunks stored.")


# -------------------------------------------------------------------------
# Phase 4: Upload Candidate Similarity Search
# -------------------------------------------------------------------------
def run_phase4_demo() -> None:
    print_banner("PHASE 4: UPLOAD INTERCEPTION & CANDIDATE SIMILARITY SEARCH")
    vault_dir = Path("data/confidential_vault")
    vault_dir.mkdir(parents=True, exist_ok=True)
    chunk_db = ChunkIndexDB()
    vector_store = VectorStore()
    indexer = VaultIndexer(vault_path=vault_dir, chunk_index_db=chunk_db, vector_store=vector_store, chunk_size=300, chunk_overlap=50)

    doc1 = vault_dir / "merger_agreement_alphacorp.md"
    doc1.write_text(
        "# Strictly Confidential: AlphaCorp Acquisition Agreement\n"
        "Total acquisition price is $120,000,000 payable in cash and equity. Closing Nov 30, 2027.",
        encoding="utf-8",
    )
    indexer.full_sync()
    scanner = UploadScanner(vector_store=vector_store, similarity_threshold=0.65)

    scenarios = [
        ("Direct / Paraphrased Confidential Upload", b"Executive Memo: We have agreed to acquire AlphaCorp for $120M in late 2027."),
        ("Harmless Engineering Documentation", b"Kubernetes deployment guidelines: install helm charts and configure pods."),
    ]
    for label, content in scenarios:
        print(f"[*] Testing: {label}")
        start = time.perf_counter()
        candidates = scanner.find_candidates(content, "upload_sample.txt")
        lat = (time.perf_counter() - start) * 1000.0
        if candidates:
            print(f"    {CLR_RED}--> Candidate Matched ({lat:.1f}ms):{CLR_RESET} score={candidates[0].similarity_score:.3f} source={candidates[0].source_path}")
        else:
            print(f"    {CLR_GREEN}--> Fast Path Clean Miss ({lat:.1f}ms):{CLR_RESET} Zero candidates.")
        print()


# -------------------------------------------------------------------------
# Phase 5: Semantic Verification via Local LLM
# -------------------------------------------------------------------------
def run_phase5_demo() -> None:
    print_banner("PHASE 5: SEMANTIC VERIFICATION VIA LOCAL LLM (NEGATIVE FILTER)")
    vault_dir = Path("data/confidential_vault")
    vault_dir.mkdir(parents=True, exist_ok=True)
    chunk_db = ChunkIndexDB()
    vector_store = VectorStore()
    indexer = VaultIndexer(vault_path=vault_dir, chunk_index_db=chunk_db, vector_store=vector_store, chunk_size=300, chunk_overlap=50)

    ref_doc = vault_dir / "alphacorp_m_and_a.md"
    ref_doc.write_text(
        "# Strictly Confidential: AlphaCorp Acquisition Agreement\n"
        "Total acquisition price is fixed at $120,000,000 payable in cash and equity. Target closing Nov 30, 2027.",
        encoding="utf-8",
    )
    indexer.full_sync()
    scanner = UploadScanner(vector_store=vector_store, similarity_threshold=0.65)

    scenarios = [
        ("Substantive M&A Leak", b"Executive Memo: We agreed to acquire AlphaCorp for one hundred twenty million dollars in late 2027."),
        ("Standard NDA Boilerplate (Negative Filter Test)", b"Standard Mutual Non-Disclosure Agreement: Each party agrees to hold proprietary info in confidence."),
        ("Completely Unrelated Tech Guide", b"Quick tutorial on configuring React 19 server side rendering components."),
    ]
    for label, content in scenarios:
        print(f"[*] Scenario: {label}")
        result = scan_and_verify(content, "upload.txt", scanner)
        badge = f"{CLR_RED}[BLOCKED - MATCH]{CLR_RESET}" if result.matched else f"{CLR_GREEN}[ALLOWED - BENIGN]{CLR_RESET}"
        print(f"    Result     : {badge}")
        print(f"    Similarity : {result.similarity_score:.3f}")
        print(f"    LLM Verdict: {result.llm_verdict} ({result.llm_reason})\n")


# -------------------------------------------------------------------------
# Phase 6: Multi-Signal Risk Fusion Engine
# -------------------------------------------------------------------------
def run_phase6_demo() -> None:
    print_banner("PHASE 6: MULTI-SIGNAL RISK FUSION ENGINE")
    scenarios = [
        (
            "Scenario 1: Tier 0 Algorithmic Match (Credit Card)",
            {"tier0": [Detection("luhn", "credit_card", 1.0, (15, 34), 0)], "tier1": [Detection("email", "email", 0.8, (45, 62), 1)], "tier2": None, "vector_match": None},
            "Expected: Rule 1 short-circuits immediately to CRITICAL (score 1.0).",
        ),
        (
            "Scenario 2: Confirmed Confidential File Upload Match",
            {"tier0": [], "tier1": [], "tier2": None, "vector_match": VectorMatchResult(matched=True, matched_source_path="/vault/alphacorp_m_and_a.md", similarity_score=0.89, llm_verdict=True, llm_reason="Reveals non-public $120M acquisition price")},
            "Expected: Rule 2 short-circuits immediately to CRITICAL (score 1.0).",
        ),
        (
            "Scenario 3: Ambiguous Heuristics Confirmed Sensitive by Local LLM",
            {"tier0": [], "tier1": [Detection("entropy", "secret", 0.85, (10, 42), 1)], "tier2": LLMVerdict(is_sensitive=True, category="credentials", confidence=0.92, reason="Staging authorization token leak"), "vector_match": None},
            "Expected: Tier 2 elevates fused risk to HIGH.",
        ),
        (
            "Scenario 4: Benign Commit SHA Suppressed by LLM (False Positive Filter)",
            {"tier0": [], "tier1": [Detection("entropy", "secret", 0.80, (10, 50), 1)], "tier2": LLMVerdict(is_sensitive=False, category="code_identifier", confidence=0.95, reason="Public git commit SHA"), "vector_match": None},
            "Expected: LLM actively suppresses risk down to NONE / LOW.",
        ),
        (
            "Scenario 5: Completely Clean Developer Input",
            {"tier0": [], "tier1": [], "tier2": None, "vector_match": None},
            "Expected: Clean fast-path returns NONE (score 0.0).",
        ),
    ]
    for label, inputs, exp in scenarios:
        print(f"[*] {label}")
        print(f"    Context: {exp}")
        res = fuse(**inputs)
        badge = f"{CLR_RED}[{res.band}]{CLR_RESET}" if res.band == "CRITICAL" else f"{CLR_YELLOW}[{res.band}]{CLR_RESET}" if res.band in ("HIGH", "MEDIUM") else f"{CLR_GREEN}[{res.band}]{CLR_RESET}"
        print(f"    Fusion Result: {badge} Score: {res.score:.2f} | Reason: {res.primary_reason}\n")


# -------------------------------------------------------------------------
# Phase 6 Stream Presenter: 1000-event Live Benchmark
# -------------------------------------------------------------------------
def run_stream_demo(delay: float = 0.015, only_leaks: bool = False) -> None:
    print_banner("PHASE 6 LIVE TELEMETRY STREAM PRESENTER (1000 EVENTS)")
    data_path = Path("data/demo_stream_phase6.txt")
    if not data_path.exists():
        print(f"Error: {data_path} not found.")
        return

    lines = [ln.strip() for ln in data_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "NONE": 0}
    detector_breakdown: dict[str, int] = {}
    latencies: list[float] = []

    start_total = time.perf_counter()
    for idx, line in enumerate(lines, start=1):
        t0_start = time.perf_counter()
        t0_hits = run_tier0(line)
        t1_hits = run_tier1(line)
        risk = fuse(tier0=t0_hits, tier1=t1_hits, tier2=None, vector_match=None)
        elapsed_ms = (time.perf_counter() - t0_start) * 1000.0

        latencies.append(elapsed_ms)
        counts[risk.band] += 1
        for hit in t0_hits + t1_hits:
            detector_breakdown[hit.category] = detector_breakdown.get(hit.category, 0) + 1

        is_sensitive = risk.band in ("CRITICAL", "HIGH", "MEDIUM")
        if is_sensitive or not only_leaks:
            truncated = (line[:70] + "...") if len(line) > 70 else line
            color = CLR_RED if risk.band == "CRITICAL" else CLR_YELLOW if risk.band in ("HIGH", "MEDIUM") else CLR_GREEN
            print(f"[{idx:03d}] {color}[{risk.band:8s}]{CLR_RESET} {elapsed_ms:5.2f}ms | {truncated}")

        if delay > 0:
            time.sleep(delay)

    total_time = time.perf_counter() - start_total
    avg_lat = sum(latencies) / len(latencies) if latencies else 0.0

    print("\n" + "=" * 75)
    print(f"  {CLR_CYAN}PHASE 6 STREAM EVALUATION METRICS{CLR_RESET}")
    print("=" * 75)
    print(f"  Total Events Processed    : {len(lines)}")
    print(f"  Total Wallclock Runtime   : {total_time:.2f}s (Average: {avg_lat:.2f}ms/event)")
    print(f"  {CLR_RED}CRITICAL Risks (Score 1.0){CLR_RESET}  : {counts['CRITICAL']:3d}")
    print(f"  {CLR_YELLOW}MEDIUM/HIGH Risks{CLR_RESET}         : {counts['MEDIUM'] + counts['HIGH']:3d}")
    print(f"  {CLR_GREEN}CLEAN / Benign Passed{CLR_RESET}     : {counts['NONE'] + counts['LOW']:3d}")
    print("=" * 75 + "\n")


# -------------------------------------------------------------------------
# Main Menu & CLI Dispatcher
# -------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Unified Demonstration Runner for Local Shield DLP")
    parser.add_argument("--phase", type=int, choices=[1, 2, 3, 4, 5, 6], help="Run a specific phase demo")
    parser.add_argument("--stream", action="store_true", help="Run 1000-event live presentation stream")
    parser.add_argument("--stream-fast", action="store_true", help="Run stream benchmark without delay")
    parser.add_argument("--stream-leaks", action="store_true", help="Run stream displaying only flagged leaks")
    parser.add_argument("--all", action="store_true", help="Run all phase demos in sequence")
    args = parser.parse_args()

    if args.phase == 1:
        run_phase1_demo()
    elif args.phase == 2:
        run_phase2_demo()
    elif args.phase == 3:
        run_phase3_demo()
    elif args.phase == 4:
        run_phase4_demo()
    elif args.phase == 5:
        run_phase5_demo()
    elif args.phase == 6:
        run_phase6_demo()
    elif args.stream:
        run_stream_demo(delay=0.015, only_leaks=False)
    elif args.stream_fast:
        run_stream_demo(delay=0.0, only_leaks=False)
    elif args.stream_leaks:
        run_stream_demo(delay=0.01, only_leaks=True)
    elif args.all:
        run_phase1_demo()
        run_phase2_demo()
        run_phase3_demo()
        run_phase4_demo()
        run_phase5_demo()
        run_phase6_demo()
    else:
        print_banner("LOCAL SHIELD DLP: UNIFIED DEMONSTRATION RUNNER")
        print("Select a demonstration to run:")
        print("  1) Phase 1: Deterministic Detection Layer (Tier 0 & Tier 1)")
        print("  2) Phase 2: Local LLM Classifier (Tier 2)")
        print("  3) Phase 3: Confidential Vault & Vector Indexing")
        print("  4) Phase 4: Upload Interception & Similarity Search")
        print("  5) Phase 5: Semantic Verification via Local LLM")
        print("  6) Phase 6: Multi-Signal Risk Fusion Engine")
        print("  7) Phase 6 Live Telemetry Stream (1000 Events Animated)")
        print("  8) Phase 6 Live Telemetry Stream (Speed Benchmark)")
        print("  9) Run All Phases (1 through 6)")
        print("  0) Exit\n")
        try:
            choice = input("Enter choice [0-9]: ").strip()
            if choice == "1": run_phase1_demo()
            elif choice == "2": run_phase2_demo()
            elif choice == "3": run_phase3_demo()
            elif choice == "4": run_phase4_demo()
            elif choice == "5": run_phase5_demo()
            elif choice == "6": run_phase6_demo()
            elif choice == "7": run_stream_demo(delay=0.015, only_leaks=False)
            elif choice == "8": run_stream_demo(delay=0.0, only_leaks=False)
            elif choice == "9":
                run_phase1_demo(); run_phase2_demo(); run_phase3_demo(); run_phase4_demo(); run_phase5_demo(); run_phase6_demo()
            else:
                print("Exiting.")
        except KeyboardInterrupt:
            print("\nExited.")


if __name__ == "__main__":
    main()
