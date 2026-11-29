"""Live Presentation Demonstration for Phase 6: Risk Fusion Engine.

Streams a realistic enterprise telemetry log (data/demo_stream_phase6.txt) containing
hundreds of events: benign developer logs, code snippets, false-positive traps,
and buried high-severity secrets.

Processes each event strictly through Phase 6:
  Raw Line -> Tier 0 -> Tier 1 -> Ambiguity Escalation -> Risk Fusion Engine -> RiskResult

Usage:
  .venv\\Scripts\\python.exe scripts\\demo_phase6_stream.py                # Live animated presentation stream
  .venv\\Scripts\\python.exe scripts\\demo_phase6_stream.py --fast         # Benchmark speedrun (zero delay)
  .venv\\Scripts\\python.exe scripts\\demo_phase6_stream.py --only-leaks   # Display only flagged events
"""

import argparse
from pathlib import Path
import sys
import time

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.detection.fusion import fuse, should_escalate_tier2
from backend.detection.tiers import run_tier0, run_tier1

# ANSI terminal formatting
CLR_RESET = "\033[0m"
CLR_RED   = "\033[91;1m"
CLR_ORANGE= "\033[38;5;208;1m"
CLR_YELLOW= "\033[93;1m"
CLR_BLUE  = "\033[94m"
CLR_GREEN = "\033[92m"
CLR_GRAY  = "\033[90m"
CLR_CYAN  = "\033[96;1m"


def format_risk_badge(band: str) -> str:
    if band == "CRITICAL":
        return f"{CLR_RED}[CRITICAL - SCORE 1.00]{CLR_RESET}"
    elif band == "HIGH":
        return f"{CLR_ORANGE}[HIGH RISK]{CLR_RESET}"
    elif band == "MEDIUM":
        return f"{CLR_YELLOW}[MEDIUM RISK]{CLR_RESET}"
    elif band == "LOW":
        return f"{CLR_BLUE}[LOW RISK]{CLR_RESET}"
    else:
        return f"{CLR_GREEN}[CLEAN / NONE]{CLR_RESET}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 6 Risk Fusion Live Stream Presenter")
    parser.add_argument(
        "--file",
        type=str,
        default="data/demo_stream_phase6.txt",
        help="Path to stream text dataset",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.015,
        help="Display delay per line in seconds (default 0.015s for smooth presentation)",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Run at maximum CPU speed without delay",
    )
    parser.add_argument(
        "--only-leaks",
        action="store_true",
        help="Print only lines that trigger risk bands (skip printing clean logs)",
    )
    args = parser.parse_args()

    data_path = Path(args.file)
    if not data_path.exists():
        print(f"Error: Dataset file not found at {data_path}")
        sys.exit(1)

    lines = [ln.strip() for ln in data_path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    print("\n" + "=" * 80)
    print(f" {CLR_CYAN}LOCAL SHIELD DLP: PHASE 6 RISK FUSION ENGINE STREAM DEMO{CLR_RESET}")
    print("=" * 80)
    print(f" Dataset       : {data_path.name} ({len(lines)} simulated events)")
    print(" Pipeline      : Tier 0 (Deterministic) + Tier 1 (Heuristics) -> Phase 6 Fusion Engine")
    print(f" Presentation  : {'Full speed benchmark' if args.fast else f'Animated stream ({args.delay * 1000:.0f}ms / event)'}")
    print("=" * 80 + "\n")

    time.sleep(0.3)

    counts = {
        "CRITICAL": 0,
        "HIGH": 0,
        "MEDIUM": 0,
        "LOW": 0,
        "NONE": 0,
    }
    detector_breakdown: dict[str, int] = {}
    latencies: list[float] = []

    start_total_time = time.perf_counter()

    for idx, line in enumerate(lines, start=1):
        t0_start = time.perf_counter()

        # Phase 1: Pure deterministic detection
        t0_hits = run_tier0(line)
        t1_hits = run_tier1(line)

        # Phase 6: Escalation gating and Risk Fusion
        escalate = should_escalate_tier2(t0_hits, t1_hits)
        risk = fuse(tier0=t0_hits, tier1=t1_hits, tier2=None, vector_match=None)

        elapsed_ms = (time.perf_counter() - t0_start) * 1000.0
        latencies.append(elapsed_ms)

        counts[risk.band] += 1

        for hit in t0_hits + t1_hits:
            detector_breakdown[hit.category] = detector_breakdown.get(hit.category, 0) + 1

        # Presentation display
        is_sensitive = risk.band in ("CRITICAL", "HIGH", "MEDIUM")

        if is_sensitive or not args.only_leaks:
            truncated_line = (line[:70] + "...") if len(line) > 70 else line
            badge = format_risk_badge(risk.band)
            reason = f"({risk.primary_reason})" if is_sensitive else ""
            print(f"[{idx:03d}] {badge} {elapsed_ms:5.2f}ms | {truncated_line} {CLR_GRAY}{reason}{CLR_RESET}")

        if not args.fast and args.delay > 0:
            time.sleep(args.delay)

    total_duration = time.perf_counter() - start_total_time
    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
    p95_latency = sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0.0

    print("\n" + "=" * 80)
    print(f" {CLR_CYAN}PHASE 6 RISK FUSION - PRESENTATION EVALUATION SUMMARY{CLR_RESET}")
    print("=" * 80)
    print(f"  Total Events Processed    : {len(lines)}")
    print(f"  Total Wallclock Runtime   : {total_duration:.2f} seconds")
    print(f"  Average Latency / Event   : {avg_latency:.3f} ms")
    print(f"  P95 Latency / Event       : {p95_latency:.3f} ms")
    print("-" * 80)
    print(f"  {CLR_RED}CRITICAL Risks (Score 1.0){CLR_RESET}  : {counts['CRITICAL']:3d}  (Tier 0 Algorithmic Certainty Short-Circuit)")
    print(f"  {CLR_ORANGE}HIGH Risks{CLR_RESET}                : {counts['HIGH']:3d}  (High Entropy Secrets / Probabilistic Fusion)")
    print(f"  {CLR_YELLOW}MEDIUM Risks{CLR_RESET}              : {counts['MEDIUM']:3d}  (Ambiguous Keywords / Token Heuristics)")
    print(f"  {CLR_BLUE}LOW Risks{CLR_RESET}                 : {counts['LOW']:3d}  (Isolated Emails / Contact Identifiers)")
    print(f"  {CLR_GREEN}CLEAN / Benign Passed{CLR_RESET}     : {counts['NONE']:3d}  (Harmless Logs, Dev Commands, False-Positive Traps)")
    print("-" * 80)
    print("  Detected Threat Breakdown:")
    for cat, freq in sorted(detector_breakdown.items(), key=lambda x: -x[1]):
        print(f"    - {cat:<24} : {freq} hit(s)")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()
