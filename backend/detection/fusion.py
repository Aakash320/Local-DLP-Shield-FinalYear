"""Risk Fusion Engine (Phase 6).

Consolidates signals from:
- Tier 0 (algorithmic deterministic rules: credit cards, Aadhaar, PAN, AWS keys, DB URIs)
- Tier 1 (heuristic signals: Shannon entropy, emails, phone numbers, keywords)
- Tier 2 (local LLM text classifier: llama3.2:3b)
- Upload Vector Match (Phase 5 VectorMatchResult: vector similarity + semantic LLM verification)

Rules:
1. Tier 0 hit always short-circuits to CRITICAL immediately (deterministic, zero false-positives).
2. Confirmed Vector Match (vector_match.matched=True) always short-circuits to CRITICAL immediately.
3. Otherwise, if Tier 2 LLM was invoked, its context verdict guides the score.
4. Remaining cases compute a deterministic weighted combination against configured band thresholds.
"""

from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Any

from backend.config import load_config
from backend.matching.llm_verifier import VectorMatchResult
from .llm_detector import LLMVerdict
from .models import Detection

logger = logging.getLogger(__name__)

DEFAULT_WEIGHTS = {
    "tier1_entropy": 0.70,
    "tier1_keyword": 0.50,
    "tier1_pii": 0.35,
    "tier2_llm": 0.85,
}

DEFAULT_BANDS = {
    "critical": 0.95,
    "high": 0.70,
    "medium": 0.40,
    "low": 0.15,
}

DEFAULT_AMBIGUITY_THRESHOLD = 0.30


@dataclass(frozen=True)
class RiskResult:
    """Unified risk evaluation output for text or file upload events.

    This contract is consumed by Phase 7 (Policy Engine) and Phase 8 (Audit Logging).
    """

    score: float
    band: str  # "CRITICAL", "HIGH", "MEDIUM", "LOW", "NONE"
    primary_reason: str
    tier0_hits: list[Detection] = field(default_factory=list)
    tier1_hits: list[Detection] = field(default_factory=list)
    tier2_verdict: LLMVerdict | None = None
    vector_match: VectorMatchResult | None = None
    needs_review: bool = False
    matched_file: str | None = None


def _load_fusion_config() -> tuple[dict[str, float], dict[str, float], float]:
    """Load fusion weights and band thresholds from config.yaml."""
    try:
        cfg = load_config()
        fusion_cfg = cfg.get("fusion", {})
        weights = {**DEFAULT_WEIGHTS, **fusion_cfg.get("weights", {})}
        bands = {**DEFAULT_BANDS, **fusion_cfg.get("bands", {})}
        ambiguity_min = float(
            fusion_cfg.get("ambiguity", {}).get(
                "tier1_min_score", DEFAULT_AMBIGUITY_THRESHOLD
            )
        )
        return weights, bands, ambiguity_min
    except Exception:
        return DEFAULT_WEIGHTS, DEFAULT_BANDS, DEFAULT_AMBIGUITY_THRESHOLD


def should_escalate_tier2(
    tier0: list[Detection],
    tier1: list[Detection],
) -> bool:
    """Determine whether a text event should escalate to Tier 2 LLM.

    Returns False if:
    - Tier 0 hits exist (already short-circuits to Critical; no expensive LLM needed).
    - Tier 1 hits are empty (fast-path allow).
    Returns True if:
    - Tier 1 heuristics triggered without a decisive Tier 0 hit.
    """
    if tier0:
        return False
    if not tier1:
        return False
    return True


def fuse(
    tier0: list[Detection],
    tier1: list[Detection],
    tier2: LLMVerdict | None = None,
    vector_match: VectorMatchResult | None = None,
) -> RiskResult:
    """Deterministically fuse multi-tier detections and file vector matches into a single RiskResult."""
    weights, bands, _ = _load_fusion_config()

    # -------------------------------------------------------------------------
    # RULE 1: Tier 0 Short-Circuit (Algorithmic Certainty)
    # -------------------------------------------------------------------------
    if tier0:
        top_t0 = tier0[0]
        reason = (
            f"Tier 0 algorithmic match: {top_t0.category} ({top_t0.detector})"
        )
        return RiskResult(
            score=1.0,
            band="CRITICAL",
            primary_reason=reason,
            tier0_hits=tier0,
            tier1_hits=tier1,
            tier2_verdict=tier2,
            vector_match=vector_match,
            needs_review=False,
            matched_file=None,
        )

    # -------------------------------------------------------------------------
    # RULE 2: Confirmed Vector Match Short-Circuit (Confidential Vault Leak)
    # -------------------------------------------------------------------------
    if vector_match and vector_match.matched:
        file_name = (
            Path(vector_match.matched_source_path).name
            if vector_match.matched_source_path
            else "vault file"
        )
        reason = (
            f"Confirmed confidential file match: {file_name} "
            f"(similarity {vector_match.similarity_score:.2f}) - {vector_match.llm_reason or 'Substantive match confirmed'}"
        )
        return RiskResult(
            score=1.0,
            band="CRITICAL",
            primary_reason=reason,
            tier0_hits=tier0,
            tier1_hits=tier1,
            tier2_verdict=tier2,
            vector_match=vector_match,
            needs_review=vector_match.needs_review,
            matched_file=vector_match.matched_source_path,
        )

    # -------------------------------------------------------------------------
    # RULE 3: Tier 2 LLM Context Disambiguation
    # -------------------------------------------------------------------------
    if tier2 is not None:
        if tier2.needs_review:
            # Safe degradation on LLM timeout or communication failure
            return RiskResult(
                score=bands["high"],
                band="HIGH",
                primary_reason=f"Tier 2 review required: {tier2.reason}",
                tier0_hits=tier0,
                tier1_hits=tier1,
                tier2_verdict=tier2,
                vector_match=vector_match,
                needs_review=True,
                matched_file=None,
            )

        if tier2.is_sensitive:
            # LLM confirmed sensitive context (e.g. credentials, strategic plans)
            score = round(min(1.0, max(bands["high"], tier2.confidence * weights["tier2_llm"])), 4)
            band = "CRITICAL" if score >= bands["critical"] else "HIGH"
            reason = f"Tier 2 LLM confirmed sensitive [{tier2.category}]: {tier2.reason}"
            return RiskResult(
                score=score,
                band=band,
                primary_reason=reason,
                tier0_hits=tier0,
                tier1_hits=tier1,
                tier2_verdict=tier2,
                vector_match=vector_match,
                needs_review=False,
                matched_file=None,
            )

        # Tier 2 verified benign: actively suppress Tier 1 heuristic false-positives
        # Score is reduced by 85% to Low or None band
        score = 0.05
        band = "LOW" if score >= bands["low"] else "NONE"
        reason = f"Tier 2 LLM verified benign: {tier2.reason}"
        return RiskResult(
            score=score,
            band=band,
            primary_reason=reason,
            tier0_hits=tier0,
            tier1_hits=tier1,
            tier2_verdict=tier2,
            vector_match=vector_match,
            needs_review=False,
            matched_file=None,
        )

    # -------------------------------------------------------------------------
    # RULE 4: Tier 1 Only / Remaining Cases (Weighted Multi-Detector Combination)
    # -------------------------------------------------------------------------
    if not tier1:
        # Zero signals fired
        return RiskResult(
            score=0.0,
            band="NONE",
            primary_reason="No sensitive patterns detected (Clean)",
            tier0_hits=tier0,
            tier1_hits=tier1,
            tier2_verdict=None,
            vector_match=vector_match,
            needs_review=False,
            matched_file=None,
        )

    # Combine Tier 1 hits using probabilistic diminishing returns: S = 1 - product(1 - w_i * c_i)
    combined_score = 0.0
    for hit in tier1:
        cat = hit.category.lower()
        if "secret" in cat or hit.detector == "entropy":
            w = weights.get("tier1_entropy", 0.70)
        elif "keyword" in cat or hit.detector == "keyword":
            w = weights.get("tier1_keyword", 0.50)
        else:
            w = weights.get("tier1_pii", 0.35)

        contrib = hit.confidence * w
        combined_score = 1.0 - (1.0 - combined_score) * (1.0 - contrib)

    combined_score = round(min(1.0, combined_score), 4)

    # Map to band
    if combined_score >= bands["critical"]:
        band = "CRITICAL"
    elif combined_score >= bands["high"]:
        band = "HIGH"
    elif combined_score >= bands["medium"]:
        band = "MEDIUM"
    elif combined_score >= bands["low"]:
        band = "LOW"
    else:
        band = "NONE"

    top_t1 = max(tier1, key=lambda h: h.confidence)
    reason = f"Tier 1 heuristic match: {top_t1.category} ({top_t1.detector})"

    return RiskResult(
        score=combined_score,
        band=band,
        primary_reason=reason,
        tier0_hits=tier0,
        tier1_hits=tier1,
        tier2_verdict=None,
        vector_match=vector_match,
        needs_review=False,
        matched_file=None,
    )
