"""Live demonstration of Phase 6: Risk Fusion Engine."""

from pathlib import Path
import sys

# Ensure workspace root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.detection.fusion import fuse, should_escalate_tier2
from backend.detection.llm_detector import LLMVerdict
from backend.detection.models import Detection
from backend.matching.llm_verifier import VectorMatchResult


def main():
    print("==================================================================")
    print("   LOCAL SHIELD DLP: PHASE 6 RISK FUSION ENGINE DEMO              ")
    print("==================================================================\n")

    scenarios = [
        (
            "Scenario 1: Tier 0 Algorithmic Match (Credit Card)",
            {
                "tier0": [
                    Detection("luhn", "credit_card", 1.0, (15, 34), 0)
                ],
                "tier1": [
                    Detection("email", "email", 0.8, (45, 62), 1)
                ],
                "tier2": None,
                "vector_match": None,
            },
            "Expected: Rule 1 short-circuits immediately to CRITICAL (score 1.0).",
        ),
        (
            "Scenario 2: Confirmed Confidential File Upload Match",
            {
                "tier0": [],
                "tier1": [],
                "tier2": None,
                "vector_match": VectorMatchResult(
                    matched=True,
                    matched_source_path="/vault/alphacorp_m_and_a.md",
                    similarity_score=0.89,
                    llm_verdict=True,
                    llm_reason="Reveals non-public $120M acquisition price and Nov 2027 closing date",
                ),
            },
            "Expected: Rule 2 short-circuits immediately to CRITICAL (score 1.0).",
        ),
        (
            "Scenario 3: Tier 1 Ambiguity Confirmed Sensitive by Local LLM",
            {
                "tier0": [],
                "tier1": [
                    Detection("entropy", "secret", 0.85, (10, 42), 1)
                ],
                "tier2": LLMVerdict(
                    is_sensitive=True,
                    category="credentials",
                    confidence=0.95,
                    reason="Discloses internal active production authentication token",
                ),
                "vector_match": None,
            },
            "Expected: Rule 3 elevates to HIGH risk (score ~0.80).",
        ),
        (
            "Scenario 4: Tier 1 False Positive Suppressed by Local LLM",
            {
                "tier0": [],
                "tier1": [
                    Detection("entropy", "secret", 0.78, (12, 44), 1)
                ],
                "tier2": LLMVerdict(
                    is_sensitive=False,
                    category="benign",
                    confidence=0.92,
                    reason="Public git commit SHA hash in code snippet, no private credentials",
                ),
                "vector_match": None,
            },
            "Expected: Rule 3 actively suppresses score to LOW / NONE.",
        ),
        (
            "Scenario 5: Heuristic Keyword Only (No LLM Call)",
            {
                "tier0": [],
                "tier1": [
                    Detection("keyword", "confidential_keyword", 0.80, (0, 12), 1)
                ],
                "tier2": None,
                "vector_match": None,
            },
            "Expected: Rule 4 computes deterministic weighted score (MEDIUM).",
        ),
        (
            "Scenario 6: Completely Clean Text / File",
            {
                "tier0": [],
                "tier1": [],
                "tier2": None,
                "vector_match": None,
            },
            "Expected: Fast allow, score 0.0, band NONE.",
        ),
    ]

    for title, inputs, expectation in scenarios:
        print(f"[*] {title}")
        print(f"    {expectation}")
        escalate = should_escalate_tier2(inputs["tier0"], inputs["tier1"])
        print(f"    Should Escalate to Tier 2 LLM: {escalate}")

        result = fuse(
            tier0=inputs["tier0"],
            tier1=inputs["tier1"],
            tier2=inputs["tier2"],
            vector_match=inputs["vector_match"],
        )

        print(f"    [Fusion Result]:")
        print(f"      Risk Band:      {result.band}")
        print(f"      Risk Score:     {result.score:.4f}")
        print(f"      Primary Reason: {result.primary_reason}")
        if result.matched_file:
            print(f"      Matched File:   {Path(result.matched_file).name}")
        if result.needs_review:
            print(f"      Needs Review:   {result.needs_review}")
        print()

    print("==================================================================")
    print("   PHASE 6 DEMO COMPLETE: FUSION ENGINE DETERMINISTIC & READY     ")
    print("==================================================================")


if __name__ == "__main__":
    main()
