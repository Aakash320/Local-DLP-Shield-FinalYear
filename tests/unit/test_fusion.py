"""Unit tests for Risk Fusion Engine (Phase 6)."""

from backend.detection.fusion import RiskResult, fuse, should_escalate_tier2
from backend.detection.llm_detector import LLMVerdict
from backend.detection.models import Detection
from backend.matching.llm_verifier import VectorMatchResult


def test_fuse_tier0_short_circuit_to_critical():
    t0_card = Detection(
        detector="luhn",
        category="credit_card",
        confidence=1.0,
        span=(0, 19),
        tier=0,
    )
    t1_email = Detection(
        detector="email",
        category="email",
        confidence=0.8,
        span=(30, 45),
        tier=1,
    )

    result = fuse(tier0=[t0_card], tier1=[t1_email])

    # Invariant: Tier 0 always short-circuits to CRITICAL immediately
    assert result.score == 1.0
    assert result.band == "CRITICAL"
    assert "credit_card" in result.primary_reason
    assert "luhn" in result.primary_reason
    assert result.tier0_hits == [t0_card]
    assert result.needs_review is False


def test_fuse_vector_match_short_circuit_to_critical():
    vm = VectorMatchResult(
        matched=True,
        matched_source_path="/vault/confidential_roadmap.md",
        similarity_score=0.92,
        llm_verdict=True,
        llm_reason="Contains proprietary next-gen chip architecture specifications.",
        needs_review=False,
    )

    result = fuse(tier0=[], tier1=[], vector_match=vm)

    # Invariant: Confirmed vector match always short-circuits to CRITICAL
    assert result.score == 1.0
    assert result.band == "CRITICAL"
    assert result.matched_file == "/vault/confidential_roadmap.md"
    assert "confidential_roadmap.md" in result.primary_reason
    assert "similarity 0.92" in result.primary_reason
    assert result.needs_review is False


def test_fuse_tier0_and_vector_match_coexistence():
    """If both Tier 0 and vector match are present, system remains CRITICAL."""
    t0 = Detection("aws_key", "secret", 1.0, (0, 20), 0)
    vm = VectorMatchResult(
        matched=True,
        matched_source_path="/vault/keys.env",
        similarity_score=0.95,
        llm_verdict=True,
        llm_reason="Matches secret vault keys",
    )

    result = fuse(tier0=[t0], tier1=[], vector_match=vm)
    assert result.score == 1.0
    assert result.band == "CRITICAL"


def test_fuse_clean_inputs_yield_none():
    result = fuse(tier0=[], tier1=[])
    assert result.score == 0.0
    assert result.band == "NONE"
    assert "Clean" in result.primary_reason
    assert result.needs_review is False


def test_fuse_tier2_sensitive_elevates_to_high():
    t1 = Detection("keyword", "confidential_keyword", 0.7, (5, 17), 1)
    tier2 = LLMVerdict(
        is_sensitive=True,
        category="financial",
        confidence=0.90,
        reason="Discloses internal fiscal revenue target of 40%",
    )

    result = fuse(tier0=[], tier1=[t1], tier2=tier2)

    assert result.band in ("HIGH", "CRITICAL")
    assert result.score >= 0.70
    assert "financial" in result.primary_reason
    assert result.tier2_verdict == tier2


def test_fuse_tier2_benign_suppresses_tier1_heuristics():
    """Tier 2 acts as a negative context filter for false positives."""
    t1_entropy = Detection("entropy", "secret", 0.8, (0, 32), 1)
    tier2_benign = LLMVerdict(
        is_sensitive=False,
        category="benign",
        confidence=0.95,
        reason="Standard public git commit hash with no private credentials",
    )

    result = fuse(tier0=[], tier1=[t1_entropy], tier2=tier2_benign)

    assert result.band in ("LOW", "NONE")
    assert result.score < 0.20
    assert "verified benign" in result.primary_reason


def test_fuse_tier2_needs_review_degrades_safely():
    t1 = Detection("entropy", "secret", 0.75, (0, 25), 1)
    tier2_timeout = LLMVerdict(
        is_sensitive=True,
        category="unknown",
        confidence=0.5,
        reason="Ollama call timed out after 2 attempts",
        needs_review=True,
    )

    result = fuse(tier0=[], tier1=[t1], tier2=tier2_timeout)

    assert result.band == "HIGH"
    assert result.needs_review is True
    assert "review required" in result.primary_reason


def test_fuse_tier1_weighted_scoring_without_tier2():
    t1_keyword = Detection("keyword", "confidential_keyword", 0.8, (0, 12), 1)
    t1_email = Detection("email", "email", 0.9, (20, 35), 1)

    result = fuse(tier0=[], tier1=[t1_keyword, t1_email], tier2=None)

    assert 0.40 <= result.score < 0.95
    assert result.band in ("MEDIUM", "HIGH")
    assert result.tier1_hits == [t1_keyword, t1_email]


def test_should_escalate_tier2():
    t0 = Detection("luhn", "credit_card", 1.0, (0, 16), 0)
    t1 = Detection("keyword", "confidential_keyword", 0.7, (0, 12), 1)

    # 1. Tier 0 hit present -> never escalate (already critical)
    assert should_escalate_tier2(tier0=[t0], tier1=[t1]) is False

    # 2. Both empty -> never escalate (fast allow)
    assert should_escalate_tier2(tier0=[], tier1=[]) is False

    # 3. Only Tier 1 present -> escalate for LLM disambiguation
    assert should_escalate_tier2(tier0=[], tier1=[t1]) is True


def test_fuse_deterministic():
    t1 = Detection("keyword", "confidential_keyword", 0.8, (0, 10), 1)
    res1 = fuse(tier0=[], tier1=[t1])
    res2 = fuse(tier0=[], tier1=[t1])

    assert res1.score == res2.score
    assert res1.band == res2.band
    assert res1.primary_reason == res2.primary_reason
