"""Unit tests for Phase 5: Semantic Verification via Local LLM."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend.detection.llm_client import LLMClientError
from backend.matching.llm_verifier import (
    MatchVerdict,
    VectorMatchResult,
    scan_and_verify,
    verify_match,
)
from backend.matching.upload_scanner import Candidate, UploadScanner


def test_verify_match_substantive_leak_mocked():
    candidate = Candidate(
        source_path="/vault/merger_agreement.md",
        top_score=0.88,
        matched_chunk_ids=["chunk_01"],
        matched_chunk_texts=["AlphaCorp acquisition budget is set at $120,000,000."],
    )
    upload_text = "Executive note: Acquisition of AlphaCorp is approved at 120 million USD."

    mock_response = {
        "is_match": True,
        "confidence": 0.95,
        "reason": "Direct disclosure of proprietary AlphaCorp acquisition valuation and terms.",
    }

    with patch("backend.matching.llm_verifier.call_ollama", return_value=mock_response) as mock_call:
        verdict = verify_match(upload_text, candidate)

    assert mock_call.called
    assert verdict.is_match is True
    assert verdict.confidence == 0.95
    assert "AlphaCorp" in verdict.reason
    assert verdict.needs_review is False


def test_verify_match_boilerplate_rejection_mocked():
    """Crucial Phase 5 test: verifies that shared boilerplate is rejected by the LLM."""
    candidate = Candidate(
        source_path="/vault/standard_nda.md",
        top_score=0.74,
        matched_chunk_ids=["chunk_legal"],
        matched_chunk_texts=[
            "This Agreement and the obligations hereunder shall be governed by the laws of the State."
        ],
    )
    # Upload sharing standard boilerplate but zero confidential company secrets
    upload_text = "Standard vendor terms: This Agreement and the obligations hereunder shall be governed by the laws of the State."

    mock_response = {
        "is_match": False,
        "confidence": 0.90,
        "reason": "Shared standard governing law legal boilerplate without any proprietary business secrets.",
    }

    with patch("backend.matching.llm_verifier.call_ollama", return_value=mock_response):
        verdict = verify_match(upload_text, candidate)

    assert verdict.is_match is False
    assert verdict.confidence == 0.90
    assert "boilerplate" in verdict.reason.lower()
    assert verdict.needs_review is False


def test_verify_match_fail_safe_on_timeout():
    candidate = Candidate(
        source_path="/vault/defense_specs.py",
        top_score=0.82,
        matched_chunk_ids=["c1"],
        matched_chunk_texts=["CIPHER_SECRET = 0x9941AC08"],
    )

    with patch(
        "backend.matching.llm_verifier.call_ollama",
        side_effect=LLMClientError("Ollama connection timed out after 2 attempts"),
    ):
        verdict = verify_match("CIPHER_SECRET leaked", candidate)

    # Fail-safe principle: must flag for review, never silently pass
    assert verdict.is_match is True
    assert verdict.needs_review is True
    assert "flagged for manual review" in verdict.reason


def test_scan_and_verify_fast_path_never_calls_llm():
    """Verify that when Phase 4 finds zero candidates, the LLM is NEVER called."""
    mock_scanner = MagicMock(spec=UploadScanner)
    mock_scanner.find_candidates.return_value = []

    with patch("backend.matching.llm_verifier.call_ollama") as mock_llm:
        res = scan_and_verify(
            file_bytes=b"Public sorting algorithm code",
            filename="sort.py",
            scanner=mock_scanner,
        )

    assert mock_scanner.find_candidates.called
    assert not mock_llm.called
    assert isinstance(res, VectorMatchResult)
    assert res.matched is False
    assert res.matched_source_path is None
    assert res.similarity_score == 0.0
    assert res.llm_verdict is None
    assert "Fast Path" in res.llm_reason


def test_scan_and_verify_calls_llm_when_candidate_present():
    candidate = Candidate(
        source_path="/vault/financials.xlsx",
        top_score=0.89,
        matched_chunk_ids=["fin_01"],
        matched_chunk_texts=["Q4 EBITDA expected to exceed $22.4M."],
    )
    mock_scanner = MagicMock(spec=UploadScanner)
    mock_scanner.find_candidates.return_value = [candidate]

    mock_llm_response = {
        "is_match": True,
        "confidence": 0.98,
        "reason": "Contains non-public Q4 financial forecasts.",
    }

    with patch("backend.matching.llm_verifier.call_ollama", return_value=mock_llm_response):
        res = scan_and_verify(
            file_bytes=b"Leaked memo: Q4 EBITDA is $22.4M.",
            filename="memo.txt",
            scanner=mock_scanner,
        )

    assert res.matched is True
    assert res.matched_source_path == "/vault/financials.xlsx"
    assert res.similarity_score == 0.89
    assert res.llm_verdict is True
    assert "Q4" in res.llm_reason


def test_scan_and_verify_empty_input():
    res = scan_and_verify(file_bytes=b"")
    assert res.matched is False
    assert res.similarity_score == 0.0


@pytest.mark.llm
def test_llm_verifier_live_ollama():
    """Live test calling Ollama chat model for semantic verification."""
    candidate = Candidate(
        source_path="data/confidential_vault/project_titan.md",
        top_score=0.82,
        matched_chunk_ids=["titan_01"],
        matched_chunk_texts=[
            "Project Titan: Next-generation quantum-resistant encryption gateway for defense applications. "
            "Target budget $45,000,000 USD with Q4 2027 delivery."
        ],
    )

    # 1. Real semantic leak (rephrased secret)
    leak_text = (
        "Internal brief: Our defense quantum encryption project code-named Titan "
        "has been allocated 45 million dollars with release scheduled for late 2027."
    )
    verdict_leak = verify_match(leak_text, candidate, timeout=60.0)
    assert verdict_leak.is_match is True
    assert verdict_leak.confidence >= 0.70

    # 2. Similar legal boilerplate (should be rejected as is_match=False)
    boilerplate_text = (
        "CONFIDENTIALITY NOTICE: The contents of this email message and any attachments are intended "
        "solely for the addressee(s) and may contain confidential and/or privileged information and may be "
        "legally protected from disclosure. If you are not the intended recipient of this message, please notify sender."
    )
    verdict_boiler = verify_match(boilerplate_text, candidate, timeout=60.0)
    assert verdict_boiler.is_match is False
