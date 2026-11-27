"""Matching and upload scanning package for Local Shield DLP."""

from .llm_verifier import (
    MatchVerdict,
    VectorMatchResult,
    scan_and_verify,
    verify_match,
)
from .upload_scanner import Candidate, UploadScanner, find_candidates

__all__ = [
    "Candidate",
    "UploadScanner",
    "find_candidates",
    "MatchVerdict",
    "VectorMatchResult",
    "verify_match",
    "scan_and_verify",
]
