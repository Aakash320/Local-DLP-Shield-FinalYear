"""Semantic Verification via Local LLM (Phase 5).

Verifies whether an uploaded document that triggered a similarity candidate in Phase 4
is semantically identical to, an excerpt of, or a derivative leak of the confidential reference,
filtering out superficial similarities (shared templates, common boilerplate, public licenses).
Uses Phase 2's prompt-agnostic llm_client with strict JSON schema output.
"""

from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from backend.config import load_config
from backend.detection.llm_client import LLMClientError, call_ollama
from .upload_scanner import Candidate, UploadScanner, extract_text_from_bytes

logger = logging.getLogger(__name__)

MATCH_VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "is_match": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["is_match", "confidence", "reason"],
}

VERIFIER_SYSTEM_PROMPT = (
    "You are a local Data Loss Prevention (DLP) semantic verification analyst.\n"
    "Your objective is to determine whether an UPLOADED DOCUMENT contains, quotes, summarizes, "
    "or leaks confidential information from a REFERENCE CONFIDENTIAL DOCUMENT.\n\n"
    "Rules:\n"
    "1. Set is_match=true if the uploaded document reveals, paraphrases, summarizes, or restates "
    "confidential substance, proprietary strategy, non-public facts, or internal figures from the reference document, "
    "even if worded differently (e.g. '45 million dollars' vs '$45,000,000 USD', code translations, or executive summaries).\n"
    "2. Set is_match=false ONLY if the similarity is purely superficial, such as:\n"
    "   - Shared standard legal boilerplate or contract templates (e.g. governing law, severability, standard confidentiality email footers/disclaimers).\n"
    "   - Common public software licenses (e.g. MIT, Apache).\n"
    "   - Standard programming idioms, imports, or generic algorithmic code.\n"
    "   - Completely unrelated topics that share generic words without any proprietary facts.\n"
    "3. Be concise and explain whether proprietary substance is present."
)


@dataclass(frozen=True)
class MatchVerdict:
    """Semantic verification verdict from the local LLM."""

    is_match: bool
    confidence: float
    reason: str
    needs_review: bool = False


@dataclass(frozen=True)
class VectorMatchResult:
    """Combined vector retrieval and semantic verification result for an upload event.

    This is the primary contract consumed by Phase 6 (Risk Fusion Engine).
    """

    matched: bool
    matched_source_path: str | None
    similarity_score: float
    llm_verdict: bool | None
    llm_reason: str | None
    needs_review: bool = False


def _get_verifier_config() -> tuple[float, int]:
    """Retrieve verifier timeout and char cap from configuration."""
    try:
        cfg = load_config()
        llm_cfg = cfg.get("detection", {}).get("llm", {})
        timeout = float(llm_cfg.get("timeout_seconds", 30.0))
        max_chars = int(llm_cfg.get("max_chars", 2000))
        return timeout, max_chars
    except Exception:
        return 30.0, 2000


def verify_match(
    uploaded_content: str,
    candidate: Candidate,
    *,
    timeout: float | None = None,
) -> MatchVerdict:
    """Evaluate whether an uploaded document genuinely derives from a candidate confidential reference.

    Fails safe: on LLM timeout or connection failure, returns is_match=True with needs_review=True.
    """
    default_timeout, max_chars = _get_verifier_config()
    req_timeout = timeout if timeout is not None else default_timeout

    # Truncate content to avoid context overflow
    truncated_upload = uploaded_content[:max_chars].strip()
    source_filename = Path(candidate.source_path).name

    # Combine matched reference chunk snippets
    ref_passages = "\n---\n".join(
        snippet[:max_chars] for snippet in candidate.matched_chunk_texts[:3]
    ).strip()

    prompt = (
        f"Compare the following UPLOADED DOCUMENT against the REFERENCE CONFIDENTIAL PASSAGES.\n\n"
        f"=== REFERENCE CONFIDENTIAL DOCUMENT: {source_filename} (Similarity Score: {candidate.top_score:.2f}) ===\n"
        f"{ref_passages}\n\n"
        f"=== UPLOADED DOCUMENT EXCERPT ===\n"
        f"{truncated_upload}\n\n"
        f"Determine if the uploaded document leaks confidential substance from the reference document.\n"
        f"Respond strictly with the specified JSON schema."
    )

    try:
        raw = call_ollama(
            prompt=prompt,
            schema=MATCH_VERDICT_SCHEMA,
            system_prompt=VERIFIER_SYSTEM_PROMPT,
            timeout=req_timeout,
            temperature=0.0,
        )

        is_match = bool(raw.get("is_match", False))
        confidence = float(raw.get("confidence", 0.0))
        reason = str(raw.get("reason", "No reason provided by LLM"))

        return MatchVerdict(
            is_match=is_match,
            confidence=confidence,
            reason=reason,
            needs_review=False,
        )

    except LLMClientError as exc:
        logger.warning(
            "Phase 5 LLM verification failed for candidate %s: %s; failing safe to needs_review=True",
            candidate.source_path,
            exc,
        )
        return MatchVerdict(
            is_match=True,
            confidence=0.5,
            reason=f"LLM verification unavailable ({exc.__class__.__name__}); flagged for manual review",
            needs_review=True,
        )
    except Exception as exc:
        logger.error(
            "Unexpected error during Phase 5 verification: %s; failing safe",
            exc,
        )
        return MatchVerdict(
            is_match=True,
            confidence=0.5,
            reason=f"Verification failure: {exc}; flagged for manual review",
            needs_review=True,
        )


def scan_and_verify(
    file_bytes: bytes | None = None,
    filename: str = "upload.txt",
    file_path: Path | str | None = None,
    *,
    scanner: UploadScanner | None = None,
    timeout: float | None = None,
) -> VectorMatchResult:
    """Full Phase 4 + Phase 5 pipeline: similarity search followed by semantic LLM verification.

    Fast Path: If Phase 4 yields no candidates (zero vector matches above threshold),
    the LLM is NEVER called and returns immediately with matched=False.
    """
    upload_scanner = scanner or UploadScanner()

    # 1. Resolve raw bytes and text for verifier
    resolved_bytes = file_bytes
    if resolved_bytes is None:
        if file_path is not None:
            p = Path(file_path)
            if p.is_file():
                filename = p.name
                resolved_bytes = p.read_bytes()

    if not resolved_bytes:
        return VectorMatchResult(
            matched=False,
            matched_source_path=None,
            similarity_score=0.0,
            llm_verdict=None,
            llm_reason="Empty or unreadable upload",
            needs_review=False,
        )

    # 2. Phase 4: Retrieve candidate confidential documents
    candidates = upload_scanner.find_candidates(
        file_bytes=resolved_bytes,
        filename=filename,
    )

    # Fast path: No candidates found above threshold -> zero LLM calls
    if not candidates:
        return VectorMatchResult(
            matched=False,
            matched_source_path=None,
            similarity_score=0.0,
            llm_verdict=None,
            llm_reason="No confidential candidates found above similarity threshold (Fast Path)",
            needs_review=False,
        )

    # 3. Phase 5: Semantic verification on top candidate
    top_candidate = candidates[0]
    extracted_text = extract_text_from_bytes(resolved_bytes, filename)

    verdict = verify_match(
        uploaded_content=extracted_text,
        candidate=top_candidate,
        timeout=timeout,
    )

    return VectorMatchResult(
        matched=verdict.is_match,
        matched_source_path=top_candidate.source_path,
        similarity_score=top_candidate.top_score,
        llm_verdict=verdict.is_match,
        llm_reason=verdict.reason,
        needs_review=verdict.needs_review,
    )
