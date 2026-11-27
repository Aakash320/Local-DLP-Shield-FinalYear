"""Local embedding client using Ollama embedding models (e.g., nomic-embed-text).

Produces high-dimensional vector representations for document chunks and queries.
Supports single and batched embedding requests.
"""

import logging
from typing import Any

import httpx

from backend.config import load_config

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text"
DEFAULT_TIMEOUT = 30.0


class EmbedderError(Exception):
    """Raised when an embedding request to Ollama fails."""


def _get_embedding_config() -> tuple[str, str, float]:
    try:
        cfg = load_config()
        models = cfg.get("models", {})
        url = models.get("ollama_url") or DEFAULT_OLLAMA_URL
        model = models.get("embedding_model") or DEFAULT_EMBEDDING_MODEL
        det_llm = cfg.get("detection", {}).get("llm", {})
        timeout = float(det_llm.get("timeout_seconds", DEFAULT_TIMEOUT))
        return url, model, timeout
    except Exception:
        return DEFAULT_OLLAMA_URL, DEFAULT_EMBEDDING_MODEL, DEFAULT_TIMEOUT


def get_embedding(
    text: str,
    *,
    model: str | None = None,
    url: str | None = None,
    timeout: float | None = None,
) -> list[float]:
    """Generate a vector embedding for a single text string."""
    embeddings = get_embeddings(
        [text], model=model, url=url, timeout=timeout
    )
    if not embeddings:
        raise EmbedderError("Ollama returned no embedding for the input text")
    return embeddings[0]


def get_embeddings(
    texts: list[str],
    *,
    model: str | None = None,
    url: str | None = None,
    timeout: float | None = None,
    batch_size: int = 16,
) -> list[list[float]]:
    """Generate vector embeddings for a list of text strings in batches.

    Tries Ollama's modern /api/embed endpoint, falling back to /api/embeddings.
    """
    if not texts:
        return []

    default_url, default_model, default_timeout = _get_embedding_config()
    base_url = (url or default_url).rstrip("/")
    target_model = model or default_model
    req_timeout = timeout if timeout is not None else default_timeout

    results: list[list[float]] = []

    # Process in batches
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        batch_embeddings = _embed_batch(
            batch, target_model, base_url, req_timeout
        )
        results.extend(batch_embeddings)

    return results


def _embed_batch(
    batch: list[str],
    model: str,
    base_url: str,
    timeout: float,
) -> list[list[float]]:
    """Helper to embed a single batch of texts."""
    # Attempt 1: Modern /api/embed (supports batch input directly)
    embed_url = f"{base_url}/api/embed"
    payload: dict[str, Any] = {"model": model, "input": batch}

    for attempt in range(1, 3):
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(embed_url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    embeddings = data.get("embeddings", [])
                    if len(embeddings) == len(batch):
                        return embeddings
                elif resp.status_code == 404:
                    # Older Ollama version without /api/embed; break to fallback
                    break
                resp.raise_for_status()
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            logger.warning(
                "Ollama /api/embed attempt %d failed: %s", attempt, exc
            )

    # Fallback: Sequential calls to legacy /api/embeddings
    legacy_url = f"{base_url}/api/embeddings"
    batch_results: list[list[float]] = []
    for text in batch:
        legacy_payload = {"model": model, "prompt": text}
        success = False
        for attempt in range(1, 3):
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(legacy_url, json=legacy_payload)
                    resp.raise_for_status()
                    data = resp.json()
                    emb = data.get("embedding")
                    if emb and isinstance(emb, list):
                        batch_results.append(emb)
                        success = True
                        break
            except Exception as exc:
                logger.warning(
                    "Ollama legacy /api/embeddings attempt %d failed: %s",
                    attempt,
                    exc,
                )

        if not success:
            raise EmbedderError(
                f"Failed to generate embedding for text snippet using model '{model}' after retries."
            )

    return batch_results
