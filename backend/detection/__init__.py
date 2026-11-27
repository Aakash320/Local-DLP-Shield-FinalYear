"""Detection, classification, and risk fusion package for Local Shield DLP."""

from .fusion import RiskResult, fuse, should_escalate_tier2
from .llm_client import LLMClientError, call_ollama
from .llm_detector import LLMVerdict, classify
from .models import Detection
from .tiers import run_tier0, run_tier1

__all__ = [
    "Detection",
    "LLMVerdict",
    "RiskResult",
    "call_ollama",
    "classify",
    "fuse",
    "run_tier0",
    "run_tier1",
    "should_escalate_tier2",
    "LLMClientError",
]
